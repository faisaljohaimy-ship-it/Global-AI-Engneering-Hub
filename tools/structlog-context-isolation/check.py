"""Check request-context isolation in one bounded synthetic structlog fixture."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


WHEEL = "structlog-26.1.0-py3-none-any.whl"
WHEEL_SHA256 = "e081a26d6c373e6d201eca24eede26d8ffab07f88f477822e679183428d3d91e"
RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib/x86_64-linux-gnu/libbz2.so.1.0": "c630f057efedc12f848710d71f40283895591e5b4608539f387895c64e0553da",
    "/lib/x86_64-linux-gnu/liblzma.so.5": "7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c",
    "/lib/x86_64-linux-gnu/libssl.so.3": "9592038e92d1f41affcbb625334d0b6e788714c889104fa6d5b107cf9fd657f2",
    "/lib/x86_64-linux-gnu/libcrypto.so.3": "8ae56f0a9481280a68c19f59809cd242a07a91ad7142944d21a878221992244b",
    "/lib/x86_64-linux-gnu/libzstd.so.1": "27f07c9a49c2c956bcfb64cd4712976586a66facbf15fc7f09bc37413b5f2b21",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_scoped(directory, name, limit, *, exact_link_count=True):
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=root), "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit
                    or (exact_link_count and metadata.st_nlink != 1)):
                raise ValueError("Expected a bounded regular file in the reviewed scope")
            data = stream.read(limit + 1)
    finally:
        os.close(root)
    if not 1 <= len(data) <= limit:
        raise ValueError("Selected file exceeded its byte limit")
    return data


def review(workspace, fixture, wheelhouse):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", fixture):
        raise ValueError("Expected one JSON filename directly inside the approved workspace")
    raw = read_scoped(workspace, fixture, 512)
    wheel = read_scoped(wheelhouse, WHEEL, 128 * 1024)
    if sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel differs from the reviewed SHA-256")
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, expected in RUNTIME.items():
        source = Path(filename).resolve(strict=True)
        data = read_scoped(source.parent, source.name, 16 * 1024 * 1024, exact_link_count=False)
        if sha256(data).hexdigest() != expected:
            raise ValueError("Interpreter or native library differs from its reviewed pin")
        options.extend(("--ro-bind", filename, filename))
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-structlog-") as folder:
        artifact = Path(folder, WHEEL)
        artifact.write_bytes(wheel)
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(artifact), f"/{WHEEL}", "--ro-bind", str(worker), "/worker.py",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LANG", "C.UTF-8", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py", f"/{WHEEL}"],
            input=raw, capture_output=True, check=False, timeout=8, env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1, 2) or not result.stdout or result.stderr:
        raise ValueError("Isolated structlog runtime produced no verdict")
    value = json.loads(result.stdout)
    expected_status = {0: "matched", 1: "isolation-mismatch", 2: "refused"}[result.returncode]
    if value.get("status") != expected_status:
        raise ValueError("Isolated structlog runtime produced an inconsistent verdict")
    return result.returncode, value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--wheels", required=True, type=Path)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        code, value = review(args.workspace, args.fixture, args.wheels)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, value = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(value, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
