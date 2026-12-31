"""Check a fixed QR matrix inside the read-only F1 sandbox."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory


WHEEL = "qrcode-8.2-py3-none-any.whl"
WHEEL_SHA256 = "16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f"
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
REQUEST_MAX = 512
WHEEL_MAX = 131072


def run(wheel_path, request, sandbox):
    if len(request) > REQUEST_MAX:
        raise ValueError("QR matrix contract exceeds the byte limit")
    if Path(sys.executable).resolve() != Path(PYTHON).resolve():
        raise ValueError("Use the reviewed CPython launcher")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("CPython digest differs from the reviewed launcher")
    handle = os.open(wheel_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(handle, "rb") as wheel:
        info = os.fstat(wheel.fileno())
        if wheel_path.name != WHEEL or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected the reviewed regular wheel artifact")
        contents = wheel.read(WHEEL_MAX + 1)
    if len(contents) > WHEEL_MAX or sha256(contents).hexdigest() != WHEEL_SHA256:
        raise ValueError("QR wheel differs from the reviewed artifact")

    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-qrcode-matrix-") as directory:
        fixture = Path(directory)
        (fixture / WHEEL).write_bytes(contents)
        (fixture / "request.json").write_bytes(request)
        shutil.copyfile(worker, fixture / "worker.py")
        report = sandbox(
            [PYTHON, "-I", "-S", "-B", str(fixture / "worker.py"), WHEEL],
            cwd=fixture,
            read_paths=(str(fixture),),
            read_only=True,
            network=False,
            timeout=8,
            cpu_seconds=4,
            memory_mb=256,
            file_mb=1,
        )
    if not report["network_isolated"] or not report["fs_isolated"]:
        raise ValueError("Required read-only network isolation is unavailable")
    if report["returncode"] not in (0, 1, 2) or not report["stdout"]:
        raise ValueError("QR worker did not return a reviewed contract report")
    return report["returncode"], json.loads(report["stdout"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from engineering_os.governor import GovernorDenied, sandbox_run

    try:
        code, report = run(args.wheel, sys.stdin.buffer.read(REQUEST_MAX + 1), sandbox_run)
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    except (OSError, GovernorDenied):
        code, report = 2, {"status": "refused", "reason": "Reviewed local execution unavailable"}
    print(json.dumps(report, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
