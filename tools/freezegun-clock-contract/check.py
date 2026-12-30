"""Verify one synthetic UTC clock fixture with pinned Freezegun."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


WHEELS = {
    "freezegun-1.5.5-py3-none-any.whl": "cd557f4a75cf074e84bc374249b9dd491eaeacd61376b9eb3c423282211619d2",
    "python_dateutil-4.0.0-py3-none-any.whl": "a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c",
    "tzdata-2026.6-py2.py3-none-any.whl": "0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec",
}
RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_bounded(directory, name, maximum):
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory_fd), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 1 <= info.st_size <= maximum:
                raise ValueError("expected a bounded regular file without hard links")
            data = source.read(maximum + 1)
    finally:
        os.close(directory_fd)
    if not 1 <= len(data) <= maximum:
        raise ValueError("input exceeded its reviewed byte bounds")
    return data


def evaluate(workspace, fixture, wheelhouse):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", fixture):
        raise ValueError("expected one JSON filename directly under the authorized workspace")
    data = read_bounded(workspace, fixture, 2048)
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, expected in RUNTIME.items():
        source = Path(filename).resolve(strict=True)
        if sha256(read_bounded(source.parent, source.name, 8 * 1024 * 1024)).hexdigest() != expected:
            raise ValueError("interpreter or native library does not match the reviewed Debian pin")
        options.extend(("--ro-bind", filename, filename))
    with tempfile.TemporaryDirectory(prefix="f1-freezegun-") as folder:
        stage = Path(folder)
        for filename, expected in WHEELS.items():
            wheel = read_bounded(wheelhouse, filename, 512 * 1024)
            if sha256(wheel).hexdigest() != expected:
                raise ValueError("wheel does not match the reviewed SHA-256")
            (stage / filename).write_bytes(wheel)
        (stage / "fixture.json").write_bytes(data)
        worker = Path(__file__).resolve().with_name("worker.py")
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(worker), "/worker.py", "--ro-bind", str(stage), "/input",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LC_ALL", "C.UTF-8",
             "--setenv", "TZ", "UTC", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=8,
            env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode == 2:
        raise ValueError("invalid synthetic UTC clock fixture")
    if result.returncode not in (0, 1) or not result.stdout or result.stderr:
        raise ValueError("the pinned isolated runtime could not produce a clock verdict")
    report = json.loads(result.stdout)
    if report.get("matched") is not (result.returncode == 0):
        raise ValueError("the pinned isolated runtime returned an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        status, report = evaluate(args.workspace, args.fixture, args.runtime)
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
