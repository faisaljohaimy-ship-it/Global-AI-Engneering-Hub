"""Check an in-memory GNU MO artifact from one fixed synthetic PO fixture."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEEL = "polib-1.2.0-py2.py3-none-any.whl"
WHEEL_SHA256 = "1c77ee1b81feb31df9bca258cbc58db1bbb32d10214b173882452c73af06d62d"


def reviewed_wheel(path):
    if path.name != WHEEL:
        raise ValueError("Expected the named reviewed polib wheel")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected an independently stored regular wheel")
        data = handle.read(65537)
    if len(data) > 65536 or hashlib.sha256(data).hexdigest() != WHEEL_SHA256:
        raise ValueError("Expected the exact reviewed polib wheel bytes")
    return data


def run(args):
    if not re.fullmatch("[a-f0-9]{64}", args.expected_sha256):
        raise ValueError("Expected a lowercase SHA-256 digest")
    if hashlib.sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    artifact = reviewed_wheel(args.wheel)
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-polib-") as temporary:
        wheel = Path(temporary) / WHEEL
        wheel.write_bytes(artifact)
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(wheel), "/polib.whl", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py", args.fixture, args.expected_sha256,
        ]
        result = subprocess.run(command, capture_output=True, timeout=10, check=False,
                                env={"PATH": "/usr/bin:/bin"})
    if result.returncode not in (0, 1) or not result.stdout:
        raise ValueError(f"Isolated MO worker returned no report (exit {result.returncode})")
    return result.returncode, json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--fixture", choices=("canonical", "collapsed-context"), default="canonical")
    args = parser.parse_args()
    try:
        code, report = run(args)
    except OSError:
        code, report = 2, {"status": "refused", "reason": "Could not open the pinned wheel or start the worker"}
    except subprocess.TimeoutExpired:
        code, report = 2, {"status": "refused", "reason": "Isolated MO worker exceeded its time limit"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
