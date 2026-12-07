"""Run one bounded synthetic workbook-format fixture inside a no-network sandbox."""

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
WHEEL = "xlsxwriter-3.3.5-py3-none-any.whl"
WHEEL_SHA256 = "655bd84020f3edbff5b5b6bd188d0b9865064c999aafccdae63e44d3f9dadf7e"
STATUS = ("matched", "mismatch", "refused")


def approved_bytes(root, name, limit):
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or not 0 < metadata.st_size <= limit:
                raise ValueError("Expected a bounded single-link regular file")
            content = source.read(limit + 1)
    finally:
        os.close(directory)
    if not 0 < len(content) <= limit:
        raise ValueError("Selected file is outside its byte bound")
    return content


def evaluate(args):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", args.fixture):
        raise ValueError("Select one JSON fixture directly below the approved root")
    data = approved_bytes(args.workspace, args.fixture, 2048)
    artifact = approved_bytes(args.wheels, WHEEL, 512 * 1024)
    if sha256(artifact).hexdigest() != WHEEL_SHA256:
        raise ValueError("Expected the exact reviewed XlsxWriter wheel")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-xlsxwriter-") as temporary:
        staged = Path(temporary, WHEEL)
        staged.write_bytes(artifact)
        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=1073741824:1073741824",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(staged), f"/{WHEEL}", "--ro-bind", str(worker), "/worker.py",
            "--remount-ro", "/", "--setenv", "HOME", "/nonexistent", "--chdir", "/",
            PYTHON, "-I", "-S", "-B", "/worker.py", f"/{WHEEL}",
        ]
        child = subprocess.run(command, input=data, capture_output=True, check=False, timeout=8,
                               env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if child.returncode not in (0, 1, 2) or child.stderr or not 0 < len(child.stdout) <= 4096:
        raise ValueError("Isolated workbook check did not return a bounded verdict")
    report = json.loads(child.stdout)
    if report.get("status") != STATUS[child.returncode]:
        raise ValueError("Inconsistent workbook verdict")
    return child.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("fixture")
    try:
        code, report = evaluate(parser.parse_args())
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Scoped input or offline sandbox unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
