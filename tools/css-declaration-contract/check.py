"""Audit one bounded CSS declaration contract in a local isolated worker."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEELS = {
    "tinycss2-1.5.1-py3-none-any.whl": "3415ba0f5839c062696996998176c4a3751d18b7edaaeeb658c9ce21ec150661",
    "webencodings-0.6.1-py3-none-any.whl": "7fab6269c8bf237c657876b52058ccb182e861518d1c695c1a9aaa8c1c105d5b",
}
MAX_CONTRACT_BYTES = 8192


def read_wheel(path):
    size_limit = 65536
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Expected a separately stored wheel")
        data = handle.read(size_limit + 1)
    if len(data) > size_limit:
        raise ValueError("Wheel exceeds its reviewed size bound")
    return data


def check(wheel_dir, data):
    if len(data) > MAX_CONTRACT_BYTES:
        raise ValueError("CSS contract exceeds the byte limit")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython executable")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-css-declarations-") as private:
        staging = Path(private)
        for filename, digest in WHEELS.items():
            wheel = read_wheel(wheel_dir / filename)
            if sha256(wheel).hexdigest() != digest:
                raise ValueError(f"Wheel digest mismatch for {filename}")
            (staging / filename).write_bytes(wheel)
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--clearenv", "--die-with-parent", "--new-session",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(staging), "/wheels", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py", *WHEELS,
        ]
        result = subprocess.run(command, input=data, capture_output=True, timeout=8, check=False)
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise ValueError("Isolated CSS worker did not return a contract report")
    return result.returncode, json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    try:
        code, report = check(parser.parse_args().wheels, sys.stdin.buffer.read(MAX_CONTRACT_BYTES + 1))
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Reviewed local runtime unavailable"}
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
