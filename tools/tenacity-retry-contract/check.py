"""Verify a fixed Tenacity retry policy in an isolated local fixture."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


WHEEL = "tenacity-9.2.1-py3-none-any.whl"
WHEEL_SHA256 = "9e56f17539296baab7beabb08b92f6ee3d7be92d8be72d763360677c2ad6580e"
SCENARIOS = ("recover", "exhaust", "permanent")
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
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_wheel(directory):
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(WHEEL, flags, dir_fd=root), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 1 <= info.st_size <= 65536:
                raise ValueError("Expected one bounded regular wheel in the selected directory")
            data = stream.read(65537)
    finally:
        os.close(root)
    if hashlib.sha256(data).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel differs from the reviewed SHA-256")
    return data


def verify(wheelhouse, scenario, expected_attempts):
    wheel = read_wheel(wheelhouse)
    mounts = []
    for filename, digest in RUNTIME.items():
        with open(filename, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("Runtime differs from its reviewed SHA-256")
        mounts.extend(("--ro-bind", filename, filename))

    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-tenacity-") as folder:
        artifact = Path(folder, WHEEL)
        artifact.write_bytes(wheel)
        result = subprocess.run(
            ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
             "--proc", "/proc", *mounts, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(artifact), f"/{WHEEL}", "--ro-bind", str(worker), "/worker.py",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LANG", "C.UTF-8", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py",
             f"/{WHEEL}", scenario, str(expected_attempts)],
            stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=8,
            env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1) or not 1 <= len(result.stdout) <= 4096 or result.stderr:
        raise ValueError("Isolated runtime produced no bounded verdict")
    report = json.loads(result.stdout)
    if report.get("status") != ("matched" if result.returncode == 0 else "retry-contract-mismatch"):
        raise ValueError("Isolated runtime produced an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheels", required=True, type=Path)
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--expected-attempts", required=True, type=int, choices=range(1, 5))
    args = parser.parse_args()
    try:
        code, report = verify(args.wheels, args.scenario, args.expected_attempts)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
