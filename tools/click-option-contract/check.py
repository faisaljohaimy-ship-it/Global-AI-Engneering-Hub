"""Run a pinned Click option contract in a private offline namespace."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory


WHEEL = "click-8.5.1-py3-none-any.whl"
WHEEL_SHA256 = "8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37"
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
MAX_REQUEST = 2048


def wheel_contents(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if path.name != WHEEL or metadata.st_nlink != 1 or not stat.S_ISREG(metadata.st_mode):
            raise ValueError("Expected the reviewed regular wheel")
        contents = stream.read(262145)
    if len(contents) > 262144 or sha256(contents).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel differs from the reviewed artifact")
    return contents


def run(request, path):
    if len(request) > MAX_REQUEST:
        raise ValueError("Fixture byte limit exceeded")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("CPython differs from the reviewed executable")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-click-options-") as temporary:
        wheel = Path(temporary) / WHEEL
        wheel.write_bytes(wheel_contents(path))
        argv = [
            "/usr/bin/bwrap", "--unshare-all", "--clearenv", "--new-session", "--die-with-parent",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(wheel), f"/fixture/{WHEEL}",
            "--ro-bind", str(worker), "/fixture/worker.py",
            PYTHON, "-I", "-S", "-B", "/fixture/worker.py", str(os.stat("/proc/self/ns/net").st_ino),
        ]
        result = subprocess.run(argv, input=request, capture_output=True, timeout=8, check=False)
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise ValueError("Isolated runtime returned no reviewed result")
    return result.returncode, json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    try:
        code, report = run(sys.stdin.buffer.read(MAX_REQUEST + 1), args.wheel)
    except ValueError as exc:
        code, report = 2, {"status": "refused", "reason": str(exc)}
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Reviewed local runtime unavailable"}
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
