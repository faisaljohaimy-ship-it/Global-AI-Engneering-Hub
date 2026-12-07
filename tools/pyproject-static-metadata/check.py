"""Validate static PEP 621 metadata in a read-only, network-isolated Governor."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory


WHEELS = {
    "pyproject_metadata-0.12.1-py3-none-any.whl": (
        23452, "f7162d580a96386a8eb096da06215f981f547d1490f03055ef99e323bc2da427",
    ),
    "packaging-26.4-py3-none-any.whl": (
        140049, "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
    ),
}
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
INPUT_LIMIT = 65536


def read_regular(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        entry = os.fstat(stream.fileno())
        if not stat.S_ISREG(entry.st_mode) or not 0 < entry.st_size <= limit or entry.st_nlink != 1:
            raise ValueError("Expected one bounded regular file")
        contents = stream.read(limit + 1)
    if len(contents) != entry.st_size:
        raise ValueError("File changed during read")
    return contents


def evaluate(source, wheelhouse, sandbox):
    contents = read_regular(source, INPUT_LIMIT)
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Reviewed Python runtime unavailable")
    with TemporaryDirectory(prefix="f1-pyproject-fixture-") as private:
        root = Path(private)
        (root / "metadata-root").mkdir()
        for name, (size, digest) in WHEELS.items():
            data = read_regular(wheelhouse / name, size)
            if len(data) != size or sha256(data).hexdigest() != digest:
                raise ValueError("Wheel does not match the reviewed digest")
            (root / name).write_bytes(data)
        worker = root / "worker.py"
        worker.write_bytes(Path(__file__).with_name("worker.py").read_bytes())
        (root / "pyproject.toml").write_bytes(contents)
        run = sandbox(
            ["/usr/bin/env", "-i", PYTHON, "-I", "-S", "-B", str(worker), *WHEELS],
            cwd=root, read_paths=(str(root),), read_only=True, network=False,
            timeout=8, cpu_seconds=4, memory_mb=256, file_mb=1,
        )
    if not run["fs_isolated"] or not run["network_isolated"]:
        raise ValueError("Offline read-only isolation was not verified")
    code = run["returncode"]
    if code not in (0, 1) or run["stderr"] or not 1 <= len(run["stdout"]) <= 4096:
        raise ValueError("The check produced no bounded verdict")
    result = json.loads(run["stdout"])
    if result.get("status") != ("valid" if code == 0 else "invalid"):
        raise ValueError("Metadata verdict and exit status disagree")
    result["input_sha256"] = sha256(contents).hexdigest()
    result["isolation"] = {"filesystem": True, "network": True}
    return code, result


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
