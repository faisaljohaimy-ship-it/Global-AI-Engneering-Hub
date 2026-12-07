"""Check a bounded synthetic Python source against a fixed isort profile."""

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
    "isort-9.0.2-py3-none-any.whl": "6c29deeb39698a8717823b7f75b2ac58c5e8ab8dcf6cf31205a72a6617fb454e",
    "mypy_extensions-1.1.0-py3-none-any.whl": "1be4cccdb0f2482337c4743e60421de3a356cd97508abadd57d47403e94f5505",
}
RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_bounded(directory, name, size_limit):
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > size_limit:
                raise ValueError("expected a bounded regular file without hard links")
            data = stream.read(size_limit + 1)
    finally:
        os.close(directory_fd)
    if len(data) > size_limit:
        raise ValueError("file exceeded the byte limit")
    return data


def evaluate(workspace, name, runtime):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.py", name):
        raise ValueError("expected one Python fixture filename directly in the authorized workspace")
    code = read_bounded(workspace, name, 16384)
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, pinned_digest in RUNTIME.items():
        path = Path(filename).resolve(strict=True)
        if sha256(read_bounded(path.parent, path.name, 8 * 1024 * 1024)).hexdigest() != pinned_digest:
            raise ValueError("interpreter or runtime library does not match the reviewed Debian pin")
        options.extend(("--ro-bind", filename, filename))
    with tempfile.TemporaryDirectory(prefix="f1-isort-") as folder:
        staged = Path(folder)
        for filename, pinned_digest in WHEELS.items():
            wheel = read_bounded(runtime, filename, 256 * 1024)
            if sha256(wheel).hexdigest() != pinned_digest:
                raise ValueError("wheel does not match the reviewed SHA-256")
            (staged / filename).write_bytes(wheel)
        (staged / "fixture.py").write_bytes(code)
        worker = Path(__file__).resolve().with_name("worker.py")
        result = subprocess.run(
            [*options, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(staged), "/input", "--ro-bind", str(worker), "/worker.py",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LC_ALL", "C.UTF-8", "--chdir", "/",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=8,
            env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode == 2:
        raise ValueError("expected a syntactically valid UTF-8 Python fixture without isort directives")
    if result.returncode not in (0, 1) or not result.stdout or result.stderr:
        raise ValueError("pinned offline runtime could not produce an import-order verdict")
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
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
