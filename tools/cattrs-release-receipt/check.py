"""Check an explicit release-receipt JSON fixture in the read-only Governor."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory


PYTHON = Path("/usr/bin/python3.13")
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEELS = {
    "cattrs-26.2.1-py3-none-any.whl": "a12aaa3453dc8f633a815293179f08b7421ed18d2575c459c3c736f840beac24",
    "attrs-26.1.0-py3-none-any.whl": "c647aa4a12dfbad9333ca4e71fe62ddc36f4e63b2d260a37a8b83d2f043ac309",
    "typing_extensions-4.16.0-py3-none-any.whl": "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
}


def read_file(path, maximum):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        entry = os.fstat(stream.fileno())
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or not 0 < entry.st_size <= maximum:
            raise ValueError("Expected one bounded regular file")
        data = stream.read(maximum + 1)
    if len(data) != entry.st_size:
        raise ValueError("File changed during read")
    return data


def evaluate(receipt, wheelhouse, sandbox):
    data = read_file(receipt, 65536)
    if sha256(PYTHON.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Reviewed Python runtime unavailable")
    with TemporaryDirectory(prefix="f1-release-receipt-") as work:
        scope = Path(work)
        for name, expected in WHEELS.items():
            package = read_file(wheelhouse / name, 128 * 1024)
            if sha256(package).hexdigest() != expected:
                raise ValueError("Package digest mismatch")
            (scope / name).write_bytes(package)
        (scope / "receipt.json").write_bytes(data)
        worker = scope / "worker.py"
        worker.write_bytes(Path(__file__).with_name("worker.py").read_bytes())
        result = sandbox(
            [str(PYTHON), "-I", "-S", "-B", str(worker)],
            cwd=scope, read_paths=(str(scope),), read_only=True, network=False,
            timeout=8, cpu_seconds=4, memory_mb=256, file_mb=1,
        )
    code = result["returncode"]
    if (not result["fs_isolated"] or not result["network_isolated"] or code not in (0, 1)
            or result["stderr"] or not 1 <= len(result["stdout"]) <= 2048):
        raise ValueError("No bounded isolated verdict")
    verdict = json.loads(result["stdout"])
    if verdict.get("status") != ("valid" if code == 0 else "invalid"):
        raise ValueError("Worker status and exit code disagree")
    verdict["input_sha256"] = sha256(data).hexdigest()
    verdict["isolation"] = {"filesystem": True, "network": True}
    return code, verdict


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--wheels", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from engineering_os.governor import GovernorDenied, sandbox_run

    try:
        code, result = evaluate(args.input, args.wheels, sandbox_run)
    except (OSError, ValueError, GovernorDenied):
        code, result = 2, {"status": "refused"}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
