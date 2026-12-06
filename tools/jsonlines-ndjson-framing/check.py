"""Check one bounded synthetic NDJSON export with the pinned jsonlines reader."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


WHEELS = {
    "jsonlines-4.0.0-py3-none-any.whl": "185b334ff2ca5a91362993f42e83588a360cf95ce4b71a73548502bda52a7c55",
    "attrs-26.1.0-py3-none-any.whl": "c647aa4a12dfbad9333ca4e71fe62ddc36f4e63b2d260a37a8b83d2f043ac309",
}
RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib/x86_64-linux-gnu/libbz2.so.1.0": "c630f057efedc12f848710d71f40283895591e5b4608539f387895c64e0553da",
    "/lib/x86_64-linux-gnu/liblzma.so.5": "7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_scoped(directory, name, limit):
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=root), "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_size > limit:
                raise ValueError("Expected one bounded regular single-link file")
            data = stream.read(limit + 1)
    finally:
        os.close(root)
    if len(data) > limit:
        raise ValueError("Selected file exceeded its byte limit")
    return data


def review(workspace, fixture, wheelhouse, expected):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.(?:ndjson|jsonl)", fixture):
        raise ValueError("Expected one NDJSON filename directly inside the approved workspace")
    if not 1 <= expected <= 100:
        raise ValueError("Expected row count must be between 1 and 100")
    raw = read_scoped(workspace, fixture, 64 * 1024)
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, expected_digest in RUNTIME.items():
        source = Path(filename).resolve(strict=True)
        data = read_scoped(source.parent, source.name, 8 * 1024 * 1024)
        if sha256(data).hexdigest() != expected_digest:
            raise ValueError("Interpreter or native library differs from the Debian runtime pin")
        options.extend(("--ro-bind", filename, filename))
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-jsonlines-") as folder:
        root = Path(folder)
        for filename, expected_digest in WHEELS.items():
            data = read_scoped(wheelhouse, filename, 128 * 1024)
            if sha256(data).hexdigest() != expected_digest:
                raise ValueError("Wheel differs from its reviewed SHA-256")
            (root / filename).write_bytes(data)
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(root), "/wheels", "--ro-bind", str(worker), "/worker.py",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LANG", "C.UTF-8", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py", str(expected), *WHEELS],
            input=raw, capture_output=True, check=False, timeout=8, env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1) or not result.stdout or result.stderr:
        raise ValueError("Isolated jsonlines runtime produced no verdict")
    value = json.loads(result.stdout)
    if (value.get("status") == "matched") is not (result.returncode == 0):
        raise ValueError("Isolated jsonlines runtime produced an inconsistent verdict")
    return result.returncode, value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--wheels", required=True, type=Path)
    parser.add_argument("--expected-rows", required=True, type=int)
    args = parser.parse_args()
    try:
        code, value = review(args.workspace, args.fixture, args.wheels, args.expected_rows)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, value = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(value, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
