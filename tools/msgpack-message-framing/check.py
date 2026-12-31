"""Replay one bounded synthetic MessagePack message batch in a no-network worker."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEEL = "msgpack-1.2.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"
WHEEL_SHA256 = "7fabd415c41e62006c6641fcdf5b3e866f581c4e11c58328c0d0f69584b9577d"
STATUS = ("matched", "incomplete-final-frame", "refused")


def approved_bytes(root, name, limit):
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as source:
            file = os.fstat(source.fileno())
            if not stat.S_ISREG(file.st_mode) or file.st_nlink != 1 or not 0 < file.st_size <= limit:
                raise ValueError("Expected a bounded single-link regular file")
            data = source.read(limit + 1)
    finally:
        os.close(directory)
    if not 0 < len(data) <= limit:
        raise ValueError("Selected file is outside its byte bound")
    return data


def run(args):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", args.fixture):
        raise ValueError("Select one JSON fixture directly below the approved root")
    data = approved_bytes(args.workspace, args.fixture, 2048)
    wheel = approved_bytes(args.wheels, WHEEL, 512 * 1024)
    if sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Expected the exact reviewed MessagePack wheel")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-msgpack-") as directory:
        path = Path(directory, WHEEL)
        path.write_bytes(wheel)
        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=1073741824:1073741824",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(worker), "/worker.py", "--ro-bind", str(path), f"/{WHEEL}",
            "--remount-ro", "/", "--setenv", "HOME", "/nonexistent", "--setenv", "MSGPACK_PUREPYTHON", "1",
            "--chdir", "/", PYTHON, "-I", "-S", "-B", "/worker.py", f"/{WHEEL}",
        ]
        child = subprocess.run(command, input=data, capture_output=True, check=False, timeout=8,
                               env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if child.returncode not in (0, 1, 2) or child.stderr or not 0 < len(child.stdout) <= 8192:
        raise ValueError("Isolated frame checker did not return a bounded verdict")
    report = json.loads(child.stdout)
    if report.get("status") != STATUS[child.returncode]:
        raise ValueError("Inconsistent framing verdict")
    return child.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("fixture")
    try:
        code, report = run(parser.parse_args())
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Scoped input or offline sandbox unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
