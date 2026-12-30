"""Compare a small release artifact name contract without accessing any named paths."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory


WHEEL = "pathvalidate-3.3.1-py3-none-any.whl"
WHEEL_SHA256 = "5263baab691f8e1af96092fa5137ee17df5bdfbd6cff1fcac4d6ef4bc2e1735f"
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
MAX_REQUEST = 8192


def read_wheel(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if path.name != WHEEL or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Expected the reviewed regular wheel")
        contents = handle.read(131073)
    if len(contents) > 131072 or sha256(contents).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel digest differs")
    return contents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from engineering_os.governor import GovernorDenied, sandbox_run

    try:
        request = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(request) > MAX_REQUEST:
            raise ValueError("Name contract exceeds byte limit")
        if Path(sys.executable).resolve() != Path(PYTHON).resolve():
            raise ValueError("Use the reviewed CPython launcher")
        if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
            raise ValueError("Runtime differs from the reviewed CPython")
        worker = Path(__file__).resolve().with_name("worker.py")
        with TemporaryDirectory(prefix="f1-portable-names-") as temporary:
            fixture = Path(temporary)
            (fixture / WHEEL).write_bytes(read_wheel(args.wheel))
            (fixture / "request.json").write_bytes(request)
            shutil.copyfile(worker, fixture / "worker.py")
            result = sandbox_run(
                [PYTHON, "-I", "-S", "-B", str(fixture / "worker.py"), WHEEL],
                cwd=fixture, timeout=8, cpu_seconds=4, memory_mb=256, file_mb=1,
                network=False, read_only=True, read_paths=(str(fixture),),
            )
        if not result["network_isolated"] or not result["fs_isolated"]:
            raise ValueError("Required read-only offline isolation unavailable")
        code = result["returncode"]
        if code not in (0, 1, 2) or not result["stdout"]:
            raise ValueError("Isolated filename worker returned no report")
        report = json.loads(result["stdout"])
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    except (OSError, GovernorDenied):
        code, report = 2, {"status": "refused", "reason": "Reviewed filename runtime unavailable"}
    print(json.dumps(report, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
