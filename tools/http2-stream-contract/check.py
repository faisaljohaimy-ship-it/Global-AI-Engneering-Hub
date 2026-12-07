"""Compare two fixed in-memory HTTP/2 streams in the strict F1 sandbox."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory


WHEELS = {
    "h2-4.4.1-py3-none-any.whl": "0e25f1462b23c9cb82d9eb02e28bc706dac2a68cb457c6a0d74d63c8a2a5d0e6",
    "hpack-4.2.0-py3-none-any.whl": "858ac0b02280fa582b5080d68db0899c62a80375e0e5413a74970c5e518b6986",
    "hyperframe-6.1.0-py3-none-any.whl": "b03380493a519fce58ea5af42e4a42317bf9bd425596f7a0835ffce80f1a42e5",
}
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
MAX_INPUT = 2048


def read_wheel(path, expected):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Expected a reviewed regular wheel")
        data = handle.read(262145)
    if len(data) > 262144 or sha256(data).hexdigest() != expected:
        raise ValueError("Reviewed wheel digest differs")
    return data


def run(source, data, sandbox):
    if len(data) > MAX_INPUT:
        raise ValueError("HTTP/2 stream contract exceeds byte limit")
    if Path(sys.executable).resolve() != Path(PYTHON).resolve():
        raise ValueError("Use the reviewed CPython launcher")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Reviewed CPython digest differs")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-http2-contract-") as private:
        directory = Path(private)
        for filename, digest in WHEELS.items():
            (directory / filename).write_bytes(read_wheel(source / filename, digest))
        (directory / "request.json").write_bytes(data)
        shutil.copyfile(worker, directory / "worker.py")
        result = sandbox(
            [PYTHON, "-I", "-S", "-B", str(directory / "worker.py"), *WHEELS],
            cwd=directory, timeout=8, cpu_seconds=4, memory_mb=256, file_mb=1,
            read_only=True, network=False, read_paths=(str(directory),),
        )
    if not result["network_isolated"] or not result["fs_isolated"]:
        raise ValueError("HTTP/2 contract requires read-only offline isolation")
    if result["returncode"] not in (0, 1, 2) or not result["stdout"]:
        raise ValueError("Isolated HTTP/2 worker returned no contract report")
    return result["returncode"], json.loads(result["stdout"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from engineering_os.governor import GovernorDenied, sandbox_run

    try:
        code, report = run(args.wheels, sys.stdin.buffer.read(MAX_INPUT + 1), sandbox_run)
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    except (OSError, GovernorDenied):
        code, report = 2, {"status": "refused", "reason": "Reviewed local runtime unavailable"}
    print(json.dumps(report, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
