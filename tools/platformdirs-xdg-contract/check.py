"""Run a fixed platformdirs XDG contract in the local, offline Governor."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory


WHEEL = "platformdirs-4.14.9-py3-none-any.whl"
WHEEL_SHA256 = "d0d3a23e7ff282cfa94b77f5a22b81030dcb68ba0430f90c74f4bd8d090782ea"
WHEEL_BYTES = 94272
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"


def reviewed_wheel(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        entry = os.fstat(stream.fileno())
        if not stat.S_ISREG(entry.st_mode) or entry.st_size != WHEEL_BYTES or entry.st_nlink != 1:
            raise ValueError("Expected one bounded regular wheel")
        contents = stream.read(WHEEL_BYTES + 1)
    if len(contents) != WHEEL_BYTES or sha256(contents).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel does not match the reviewed digest")
    return contents


def evaluate(wheelhouse, profile, expectation, sandbox):
    contents = reviewed_wheel(wheelhouse / WHEEL)
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Reviewed Python runtime unavailable")
    with TemporaryDirectory(prefix="f1-xdg-fixture-") as private:
        root = Path(private)
        (root / WHEEL).write_bytes(contents)
        worker = root / "worker.py"
        worker.write_bytes(Path(__file__).with_name("worker.py").read_bytes())
        run = sandbox(
            ["/usr/bin/env", "-i", PYTHON, "-I", "-S", "-B", str(worker), WHEEL, profile, expectation],
            cwd=root, read_paths=(str(root),), read_only=True, network=False,
            timeout=8, cpu_seconds=4, memory_mb=256, file_mb=1,
        )
    if not run["fs_isolated"] or not run["network_isolated"]:
        raise ValueError("Offline read-only isolation was not verified")
    code = run["returncode"]
    if code not in (0, 1) or run["stderr"] or not 1 <= len(run["stdout"]) <= 4096:
        raise ValueError("The fixture produced no bounded verdict")
    result = json.loads(run["stdout"])
    expected = "matched" if code == 0 else "xdg-contract-mismatch"
    if result.get("status") != expected:
        raise ValueError("Fixture verdict and exit status disagree")
    result["isolation"] = {"filesystem": True, "network": True}
    return code, result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("--profile", choices=("explicit", "fallback"), default="explicit")
    parser.add_argument("--expect", choices=("correct", "wrong-cache"), default="correct")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from engineering_os.governor import GovernorDenied, sandbox_run

    try:
        code, result = evaluate(args.wheels, args.profile, args.expect, sandbox_run)
    except (OSError, ValueError, GovernorDenied):
        code, result = 2, {"status": "refused"}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
