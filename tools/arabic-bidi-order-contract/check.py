"""Compare a synthetic Arabic bidirectional ordering contract without rendering."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEEL = "python_bidi-0.6.12-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
WHEEL_SHA256 = "862d4c6035f9b75f86ba450d42bebf8cca1ed97a2badb07b5638877fc95bdc97"
MODULES = ("bidi/algorithm.py", "bidi/mirror.py")
MAX_REQUEST_BYTES = 2048


def approved_wheel(path):
    if path.name != WHEEL:
        raise ValueError("Expected the named reviewed Python BiDi wheel")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected an independently stored regular wheel")
        data = handle.read(512 * 1024 + 1)
    if len(data) > 512 * 1024 or sha256(data).hexdigest() != WHEEL_SHA256:
        raise ValueError("Expected the exact reviewed Python BiDi wheel bytes")
    return data


def evaluate(path):
    data = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
    if len(data) > MAX_REQUEST_BYTES:
        raise ValueError("Bidirectional contract exceeds its size limit")
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-bidi-order-") as temporary:
        stage = Path(temporary)
        (stage / "bidi").mkdir()
        with ZipFile(BytesIO(approved_wheel(path))) as wheel:
            for module in MODULES:
                (stage / module).write_bytes(wheel.read(module))
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--new-session", "--die-with-parent", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(stage), "/verified", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py",
        ]
        result = subprocess.run(command, input=data, capture_output=True, timeout=8,
                                check=False, env={"PATH": "/usr/bin:/bin"})
    if result.returncode not in (0, 1, 2) or result.stderr or not result.stdout:
        raise ValueError("Isolated BiDi worker did not return a verdict")
    report = json.loads(result.stdout)
    if report.get("status") != ("matched", "order-mismatch", "refused")[result.returncode]:
        raise ValueError("Inconsistent BiDi verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    try:
        code, report = evaluate(parser.parse_args().wheel)
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Isolated BiDi runtime unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
