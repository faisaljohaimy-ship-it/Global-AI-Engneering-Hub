"""Verify the decoded SHA-256 of a bounded offline XZ artifact."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import tempfile
import time


VERSION = "5.8.1-1+deb13u2"
MAX_INPUT = 8 * 1024 * 1024
MAX_OUTPUT = 16 * 1024 * 1024
RUNTIME = {
    "xz": (105_160, "133d08171b67ba0216b26bfd523b91442a91a1a9a253ba016849b85b6f70d088"),
    "liblzma.so.5": (198_832, "7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c"),
}


class InvalidStream(ValueError):
    pass


def read_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a regular file within its byte limit.")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The file exceeded its byte limit while reading it.")
    return data


def stream_digest(binary, folder, limit):
    arguments = [binary, "--format=xz", "--decompress", "--stdout", "--memlimit-decompress=16MiB",
                 "--threads=1", "--", "artifact.xz"]
    deadline = time.monotonic() + 10
    digest = hashlib.sha256()
    observed = 0
    with subprocess.Popen(arguments, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env={"HOME": str(folder), "LANG": "C.UTF-8", "LD_LIBRARY_PATH": str(folder)}) as process:
        try:
            descriptor = process.stdout.fileno()
            with selectors.DefaultSelector() as selector:
                selector.register(descriptor, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise TimeoutError("XZ verification exceeded ten seconds.")
                    block = os.read(descriptor, min(64 * 1024, limit - observed + 1))
                    if not block:
                        break
                    observed += len(block)
                    if observed > limit:
                        raise InvalidStream("XZ decoded output exceeded the byte limit.")
                    digest.update(block)
            if process.wait(timeout=max(0, deadline - time.monotonic())) != 0:
                raise InvalidStream("XZ rejected the stream or its decoder memory requirement.")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    return observed, digest.hexdigest()


def verify(runtime, data, max_bytes):
    with tempfile.TemporaryDirectory(prefix="f1-xz-integrity-") as directory:
        folder = Path(directory)
        for name, (size, expected) in RUNTIME.items():
            content = read_regular(runtime / name, size)
            if len(content) != size or hashlib.sha256(content).hexdigest() != expected:
                raise ValueError("The XZ executable or liblzma differs from the reviewed Debian runtime.")
            (folder / name).write_bytes(content)
        binary = folder / "xz"
        binary.chmod(0o500)
        (folder / "artifact.xz").write_bytes(data)
        return stream_digest(binary, folder, max_bytes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True, help="Reviewed Debian amd64 runtime directory")
    parser.add_argument("--sha256", required=True, help="Expected SHA-256 of decoded bytes")
    parser.add_argument("--max-bytes", required=True, type=int)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        candidate = workspace / args.artifact
        parent = candidate.parent.resolve(strict=True)
        if args.artifact.is_absolute() or not parent.is_relative_to(workspace) or candidate.suffix != ".xz":
            raise ValueError("Expected a relative .xz file within the approved workspace.")
        if not 0 <= args.max_bytes <= MAX_OUTPUT or not re.fullmatch(r"[a-f0-9]{64}", args.sha256):
            raise ValueError("Specify a lowercase SHA-256 digest and decoded byte cap between 0 and 16 MiB.")
        data = read_regular(parent / candidate.name, MAX_INPUT)
        size, observed = verify(args.runtime, data, args.max_bytes)
    except InvalidStream as error:
        print(json.dumps({"matched": False, "reason": str(error), "version": VERSION}, sort_keys=True))
        return 1
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    matched = observed == args.sha256
    print(json.dumps({"matched": matched, "decoded_bytes": size, "sha256": observed, "version": VERSION}, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
