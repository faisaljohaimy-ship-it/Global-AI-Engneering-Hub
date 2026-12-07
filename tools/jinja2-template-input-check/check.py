"""Check Jinja2 context references in one bounded authorized JSON fixture."""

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
    "jinja2-3.1.6-py3-none-any.whl": "85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67",
    "markupsafe-3.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl":
        "434139499bb20b502ed3baa1f169e618f924a97e7a777fea1a49446d80106cf6",
}
NATIVE_RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}
OUTCOMES = ("matched", "mismatch", "refused")


def read_bounded(directory, name, limit):
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory_fd), "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or not 1 <= metadata.st_size <= limit:
                raise ValueError("select an independently stored regular file within the byte bound")
            contents = source.read(limit + 1)
    finally:
        os.close(directory_fd)
    if not 1 <= len(contents) <= limit:
        raise ValueError("input exceeded its byte bound")
    return contents


def evaluate(workspace, fixture, wheelhouse):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", fixture):
        raise ValueError("select a JSON fixture directly under the authorized workspace")
    data = read_bounded(workspace, fixture, 16 * 1024)
    command = [
        "/usr/bin/prlimit", "--cpu=4:4", "--as=1073741824:1073741824", "/usr/bin/bwrap",
        "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
    ]
    for filename, expected in NATIVE_RUNTIME.items():
        source = Path(filename).resolve(strict=True)
        if sha256(read_bounded(source.parent, source.name, 8 * 1024 * 1024)).hexdigest() != expected:
            raise ValueError("CPython or a native library does not match its reviewed SHA-256")
        command.extend(("--ro-bind", filename, filename))
    with TemporaryDirectory(prefix="f1-jinja2-") as folder:
        staged = Path(folder)
        for filename, expected in WHEELS.items():
            wheel = read_bounded(wheelhouse, filename, 256 * 1024)
            if sha256(wheel).hexdigest() != expected:
                raise ValueError("wheel does not match its reviewed SHA-256")
            (staged / filename).write_bytes(wheel)
        worker = Path(__file__).resolve().with_name("worker.py")
        result = subprocess.run(
            [*command, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(worker), "/worker.py", "--ro-bind", str(staged), "/packages",
             "--remount-ro", "/", "--setenv", "HOME", "/nonexistent", "--chdir", "/", "--",
             "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py"],
            input=data, capture_output=True, timeout=8, check=False, env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1, 2) or result.stderr or not 1 <= len(result.stdout) <= 32768:
        raise ValueError("the isolated parser did not produce a bounded verdict")
    report = json.loads(result.stdout)
    if report.get("status") != OUTCOMES[result.returncode]:
        raise ValueError("the isolated parser returned an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        code, report = evaluate(args.workspace, args.fixture, args.runtime)
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "scoped input or isolated parser unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
