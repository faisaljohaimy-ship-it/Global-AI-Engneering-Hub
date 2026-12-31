"""Check read-only JSON Pointer resolution on one fixed synthetic document."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


WHEEL = "jsonpointer-3.12-py3-none-any.whl"
WHEEL_SHA256 = "89f391335ee2719ae72149e1bf30a4d4c7c5d92f15a3f53faa8d20cc7c6c7f19"
RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}
STATUSES = ("matched", "mismatch", "refused")


def read_scoped(directory, name, limit, *, single_link=True):
    root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        with os.fdopen(os.open(name, flags, dir_fd=root), "rb") as file:
            metadata = os.fstat(file.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit
                    or (single_link and metadata.st_nlink != 1)):
                raise ValueError("select a bounded regular file in the reviewed scope")
            contents = file.read(limit + 1)
    finally:
        os.close(root)
    if not 1 <= len(contents) <= limit:
        raise ValueError("file exceeds its reviewed size bound")
    return contents


def check(workspace, fixture, wheelhouse):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", fixture):
        raise ValueError("select one JSON fixture directly under the authorized root")
    data = read_scoped(workspace, fixture, 2048)
    wheel = read_scoped(wheelhouse, WHEEL, 32 * 1024)
    if sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("wheel does not match its reviewed SHA-256")
    options = [
        "/usr/bin/prlimit", "--cpu=4:4", "--as=536870912:536870912", "/usr/bin/bwrap",
        "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
    ]
    for filename, digest in RUNTIME.items():
        source = Path(filename).resolve(strict=True)
        payload = read_scoped(source.parent, source.name, 8 * 1024 * 1024, single_link=False)
        if sha256(payload).hexdigest() != digest:
            raise ValueError("CPython or native library differs from its reviewed pin")
        options.extend(("--ro-bind", filename, filename))
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-jsonpointer-") as folder:
        stage = Path(folder, WHEEL)
        stage.write_bytes(wheel)
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(stage), f"/{WHEEL}", "--ro-bind", str(worker), "/worker.py",
             "--remount-ro", "/", "--setenv", "HOME", "/nonexistent", "--setenv", "LANG", "C.UTF-8",
             "--chdir", "/", "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py", f"/{WHEEL}"],
            input=data, capture_output=True, check=False, timeout=8, env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1, 2) or result.stderr or not 1 <= len(result.stdout) <= 8192:
        raise ValueError("isolated JSON Pointer runtime did not produce a bounded verdict")
    report = json.loads(result.stdout)
    if report.get("status") != STATUSES[result.returncode]:
        raise ValueError("isolated JSON Pointer runtime returned an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--wheels", required=True, type=Path)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        code, report = check(args.workspace, args.fixture, args.wheels)
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "scoped fixture or isolated runtime unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
