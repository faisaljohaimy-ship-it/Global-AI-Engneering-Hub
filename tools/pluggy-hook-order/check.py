"""Check a fixed pluggy hook order using F1's strict sandbox."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory


WHEEL = "pluggy-1.7.0-py3-none-any.whl"
WHEEL_DIGEST = "7dd7b0d8832ba3cb632c306926ded123429211b83641b35dc5c41ad2d34f9bec"
PYTHON = "/usr/bin/python3.13"
PYTHON_DIGEST = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"


def run(wheel_path, request, sandbox):
    if len(request) > 2048:
        raise ValueError("Hook order contract exceeds byte limit")
    if Path(sys.executable).resolve() != Path(PYTHON).resolve() or sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_DIGEST:
        raise ValueError("Use the reviewed CPython launcher")
    handle = os.open(wheel_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(handle, "rb") as wheel:
        metadata = os.fstat(wheel.fileno())
        if wheel_path.name != WHEEL or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Expected a reviewed regular wheel")
        contents = wheel.read(131073)
    if len(contents) > 131072 or sha256(contents).hexdigest() != WHEEL_DIGEST:
        raise ValueError("Pluggy wheel differs from the reviewed artifact")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-hook-order-") as temporary:
        fixture = Path(temporary)
        (fixture / WHEEL).write_bytes(contents)
        (fixture / "request.json").write_bytes(request)
        shutil.copyfile(worker, fixture / "worker.py")
        report = sandbox(
            [PYTHON, "-I", "-S", "-B", str(fixture / "worker.py"), WHEEL],
            cwd=fixture, read_paths=(str(fixture),), read_only=True, network=False,
            timeout=8, cpu_seconds=4, memory_mb=256, file_mb=1,
        )
    if not report["network_isolated"] or not report["fs_isolated"]:
        raise ValueError("Required read-only network isolation is unavailable")
    if report["returncode"] not in (0, 1, 2) or not report["stdout"]:
        raise ValueError("Hook worker did not return a contract report")
    return report["returncode"], json.loads(report["stdout"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from engineering_os.governor import GovernorDenied, sandbox_run

    try:
        code, report = run(args.wheel, sys.stdin.buffer.read(2049), sandbox_run)
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    except (OSError, GovernorDenied):
        code, report = 2, {"status": "refused", "reason": "Reviewed local execution unavailable"}
    print(json.dumps(report, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
