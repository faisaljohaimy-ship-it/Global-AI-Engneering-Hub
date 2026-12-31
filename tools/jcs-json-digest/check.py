"""Compute a bounded RFC 8785 digest using an isolated pinned canonicalizer."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryFile


VERSION = "0.1.4"
WHEEL_BYTES = 9240
WHEEL_SHA256 = "520d690b448ecf0703691c76e1a34a24ddcd4fc5bc41d589cb7c58ec651bcd48"
CPYTHON_SHA256 = "fa67443527ed9647f760d807e2a38f26340757123e643c4639cf273ed15d5ea7"
INPUT_LIMIT = 16 * 1024
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def read_regular(path, limit, directory=None):
    with os.fdopen(os.open(path, FILE_FLAGS, dir_fd=directory), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected a regular file stored independently")
        data = source.read(limit + 1)
    if not 1 <= len(data) <= limit:
        raise ValueError("file is empty or exceeds its byte limit")
    return data


def fixture_bytes(workspace, entry):
    if entry.suffix != ".json" or entry.is_absolute() or ".." in entry.parts:
        raise ValueError("expected a relative JSON fixture under the authorized workspace")
    directory = os.open(workspace, DIR_FLAGS)
    try:
        for part in entry.parts[:-1]:
            child = os.open(part, DIR_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        return read_regular(entry.name, INPUT_LIMIT, directory)
    finally:
        os.close(directory)


def reviewed_interpreter():
    root = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if not interpreter.is_relative_to(root) or root in (Path("/"), Path("/usr")):
        raise ValueError("expected the reviewed isolated Python prefix")
    with interpreter.open("rb") as executable:
        if hashlib.file_digest(executable, "sha256").hexdigest() != CPYTHON_SHA256:
            raise ValueError("interpreter does not match the reviewed CPython executable")
    return root, interpreter


def canonicalize(wheel, raw):
    artifact = read_regular(wheel, WHEEL_BYTES)
    if len(artifact) != WHEEL_BYTES or hashlib.sha256(artifact).hexdigest() != WHEEL_SHA256:
        raise ValueError("wheel digest does not match the reviewed canonicalizer")
    base, interpreter = reviewed_interpreter()
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryFile() as staged:
        staged.write(artifact)
        staged.seek(0)
        fd = staged.fileno()
        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=536870912:536870912",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(base), str(base), "--ro-bind-data", str(fd), "/tool/rfc8785.whl",
            "--ro-bind", str(worker), "/tool/worker.py", "--dir", "/isolated", "--remount-ro", "/",
            "--setenv", "HOME", "/isolated", "--chdir", "/isolated",
            "--", str(interpreter), "-I", "-S", "-B", "/tool/worker.py",
        ]
        result = subprocess.run(command, input=raw, capture_output=True, pass_fds=(fd,), check=False,
                                timeout=8, env={"PATH": "/usr/bin:/bin"})
    if result.returncode == 2 and not result.stdout and not result.stderr:
        raise ValueError("input is outside the bounded UTF-8 JSON and safe numeric domain")
    if result.returncode or result.stderr or not 1 <= len(result.stdout) <= 1024:
        raise ValueError("isolated canonicalizer did not return a bounded report")
    report = json.loads(result.stdout)
    if (not isinstance(report, dict) or set(report) != {"version", "canonical_bytes", "canonical_sha256"}
            or report["version"] != VERSION or type(report["canonical_bytes"]) is not int
            or not 1 <= report["canonical_bytes"] <= 4 * INPUT_LIMIT
            or not isinstance(report["canonical_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", report["canonical_sha256"])):
        raise ValueError("isolated canonicalizer report failed validation")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--expected-sha256")
    args = parser.parse_args()
    try:
        if args.expected_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", args.expected_sha256):
            raise ValueError("expected SHA-256 must contain 64 lowercase hexadecimal digits")
        report = canonicalize(args.wheel, fixture_bytes(args.workspace.resolve(strict=True), args.fixture))
    except (OSError, subprocess.TimeoutExpired):
        report = {"status": "refused", "reason": "could not read the scoped input or run the isolated canonicalizer"}
        code = 2
    except ValueError as error:
        report = {"status": "refused", "reason": str(error)}
        code = 2
    else:
        matched = args.expected_sha256 == report["canonical_sha256"]
        report["status"] = ("canonicalized" if args.expected_sha256 is None
                            else "matched" if matched else "digest-mismatch")
        code = int(args.expected_sha256 is not None and not matched)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
