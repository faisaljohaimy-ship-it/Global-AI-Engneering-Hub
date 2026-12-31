"""Replay the reviewed python-dotenv in-memory parsing contract offline."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


WHEEL = "python_dotenv-1.2.4-py3-none-any.whl"
WHEEL_SHA256 = "42269a8a5b3fd54ffa6f3d84b18abed50064717576b4ecf03dc4a55d8aa04fdc"
RUNTIME = {
    "/usr/bin/env": "eb1c64bbc9908afcdf8cb48524f17112d8dd76a249f80dee2f01da14747b3b6e",
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib/x86_64-linux-gnu/libbz2.so.1.0": "c630f057efedc12f848710d71f40283895591e5b4608539f387895c64e0553da",
    "/lib/x86_64-linux-gnu/liblzma.so.5": "7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_scoped(directory, name, limit, *, single_link):
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=root), "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit
                    or (single_link and metadata.st_nlink != 1)):
                raise ValueError("Expected a bounded regular artifact")
            data = stream.read(limit + 1)
    finally:
        os.close(root)
    if not 1 <= len(data) <= limit:
        raise ValueError("Artifact exceeds byte bound")
    return data


def review(wheelhouse, reference, bare):
    wheel = read_scoped(wheelhouse, WHEEL, 64 * 1024, single_link=True)
    if sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Wheel differs from the reviewed SHA-256")
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, expected in RUNTIME.items():
        source = Path(filename).resolve(strict=True)
        runtime = read_scoped(source.parent, source.name, 8 * 1024 * 1024, single_link=False)
        if sha256(runtime).hexdigest() != expected:
            raise ValueError("Runtime differs from its reviewed SHA-256")
        options.extend(("--ro-bind", filename, filename))
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-dotenv-fixture-") as directory:
        artifact = Path(directory, WHEEL)
        artifact.write_bytes(wheel)
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(artifact), f"/{WHEEL}", "--ro-bind", str(worker), "/worker.py",
             "--remount-ro", "/", "--chdir", "/", "--", "/usr/bin/env", "-i",
             "/usr/bin/python3.13", "-I", "-S", "-B",
             "-X", "utf8=1", "/worker.py", f"/{WHEEL}", reference, bare],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=8, check=False, env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1) or result.stderr or not 1 <= len(result.stdout) <= 4096:
        raise ValueError("Isolated dotenv runtime produced no bounded verdict")
    report = json.loads(result.stdout)
    expected_status = "matched" if not result.returncode else "dotenv-stream-contract-mismatch"
    if report.get("status") != expected_status:
        raise ValueError("Isolated dotenv runtime produced an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("--expect-reference", choices=("expanded", "literal"), default="expanded")
    parser.add_argument("--expect-bare", choices=("null", "empty"), default="null")
    args = parser.parse_args()
    try:
        code, result = review(args.wheels, args.expect_reference, args.expect_bare)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        code, result = 2, {"status": "refused"}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
