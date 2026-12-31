"""Audit grapheme boundaries with the fixed regex Unicode matcher."""

import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


PYTHON = "/usr/bin/python3.13"
WHEEL = "regex-2026.12.2-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"
WHEEL_SHA256 = "6bcc7d206a1f28730167d7802f43408788c020281035cf15bec2f29289d64907"
EXTENSION = "regex/_regex.cpython-313-x86_64-linux-gnu.so"
MODULES = ("regex/__init__.py", "regex/_main.py", "regex/_regex_core.py", EXTENSION)
MAX_REQUEST = 16384
RUNTIME_DIGESTS = {
    PYTHON: "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/usr/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
    "/usr/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/usr/lib/x86_64-linux-gnu/libpthread.so.0": "85e21f7dba0394411d00959176fd18b470e575b0b05f1f4f41e5636802ce0500",
    "/usr/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/usr/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/usr/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
}


def read_wheel(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        meta = os.fstat(handle.fileno())
        if path.name != WHEEL or not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("Expected the reviewed regular wheel")
        wheel = handle.read(1024 * 1024 + 1)
    if len(wheel) > 1024 * 1024 or sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel digest mismatch")
    return wheel


def check(wheel_path, request):
    if len(request) > MAX_REQUEST:
        raise ValueError("Grapheme contract exceeds byte limit")
    for path, digest in RUNTIME_DIGESTS.items():
        if sha256(Path(path).read_bytes()).hexdigest() != digest:
            raise ValueError("Reviewed CPython runtime artifact differs")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-grapheme-contract-") as private:
        staging = Path(private)
        (staging / "regex").mkdir()
        with ZipFile(io.BytesIO(read_wheel(wheel_path))) as verified:
            for filename in MODULES:
                (staging / filename).write_bytes(verified.read(filename))
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--new-session", "--die-with-parent", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(staging), "/verified", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py",
        ]
        result = subprocess.run(command, input=request, capture_output=True, timeout=8, check=False)
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise ValueError("Isolated grapheme matcher returned no report")
    return result.returncode, json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    try:
        code, report = check(parser.parse_args().wheel, sys.stdin.buffer.read(MAX_REQUEST + 1))
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Reviewed grapheme runtime unavailable"}
    print(json.dumps(report, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
