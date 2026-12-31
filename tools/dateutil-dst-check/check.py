"""Check a synthetic local-time schedule with pinned dateutil and IANA data."""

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


def read_file(directory, name, limit):
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        with os.fdopen(descriptor, "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                raise ValueError("expected a bounded regular file without hard links")
            data = file.read(limit + 1)
    finally:
        os.close(directory_fd)
    if len(data) > limit:
        raise ValueError("file exceeded the byte limit")
    return data


def evaluate(workspace, name, wheelhouse):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", name):
        raise ValueError("expected one JSON filename directly in the authorized workspace")
    data = read_file(workspace, name, 8192)
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, expected in RUNTIME.items():
        path = Path(filename).resolve(strict=True)
        if sha256(read_file(path.parent, path.name, 8 * 1024 * 1024)).hexdigest() != expected:
            raise ValueError("interpreter or runtime library does not match the reviewed Debian pin")
        options.extend(("--ro-bind", filename, filename))
    with tempfile.TemporaryDirectory(prefix="f1-dateutil-") as directory:
        stage = Path(directory)
        for filename, expected in WHEELS.items():
            wheel = read_file(wheelhouse, filename, 512 * 1024)
            if sha256(wheel).hexdigest() != expected:
                raise ValueError("wheel does not match the reviewed SHA-256")
            (stage / filename).write_bytes(wheel)
        (stage / "schedule.json").write_bytes(data)
        worker = Path(__file__).resolve().with_name("worker.py")
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(stage), "/input", "--ro-bind", str(worker), "/worker.py",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LC_ALL", "C.UTF-8", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=8,
            env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode == 2:
        raise ValueError("invalid local-time schedule")
    if result.returncode not in (0, 1) or not result.stdout or result.stderr:
        raise ValueError("pinned offline runtime could not produce a schedule verdict")
    report = json.loads(result.stdout)
    if report.get("matched") is not (result.returncode == 0):
        raise ValueError("pinned offline runtime returned an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        code, report = evaluate(args.workspace, args.fixture, args.runtime)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
