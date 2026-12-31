"""Compare one authorized synthetic NATS subject-delivery fixture offline."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


WANTED_BINARY_SHA256 = "c1a56aca1f0210120dd816a345a7da7561ad0adee9bcac59e1be5d7d111031f2"
BINARY_SIZE = 19_117_749
PYTHON_RUNTIME = {
    "/usr/bin/python3.13": "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9",
    "/lib/x86_64-linux-gnu/libc.so.6": "9792e3cbb541c8f44c7acf5f14f4022ea62998ecc787d326bed4d8b6547dfd92",
    "/lib/x86_64-linux-gnu/libm.so.6": "6d567d53e895273ca14a1f9dc164fc6c8d39aed2f60aa46a733c2784228915f3",
    "/lib/x86_64-linux-gnu/libz.so.1": "6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd",
    "/lib/x86_64-linux-gnu/libexpat.so.1": "36e7e50d21edcabed383bfddc594bb261c1c7cce456afdf23c5f53e849cda67c",
    "/lib64/ld-linux-x86-64.so.2": "c8438e4fde1934e61c88311633f00949ff645d5c04cdb8671fa3d78164d2f307",
}


def read_file(directory, filename, limit):
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(filename, flags, dir_fd=directory_fd), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 1 <= info.st_size <= limit:
                raise ValueError("expected a nonempty, independently stored bounded regular file")
            contents = source.read(limit + 1)
    finally:
        os.close(directory_fd)
    if not 1 <= len(contents) <= limit:
        raise ValueError("input does not match the reviewed byte limits")
    return contents


def sandbox_options():
    options = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for filename, expected in PYTHON_RUNTIME.items():
        resolved = Path(filename).resolve(strict=True)
        contents = read_file(resolved.parent, resolved.name, 8 * 1024 * 1024)
        if sha256(contents).hexdigest() != expected:
            raise ValueError("interpreter or native library does not match the reviewed Debian pin")
        options.extend(("--ro-bind", filename, filename))
    return options


def evaluate(workspace, name, runtime):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", name):
        raise ValueError("expected one JSON filename directly under the authorized workspace")
    data = read_file(workspace, name, 4096)
    server = read_file(runtime, "nats-server", BINARY_SIZE)
    if len(server) != BINARY_SIZE or sha256(server).hexdigest() != WANTED_BINARY_SHA256:
        raise ValueError("nats-server does not match the reviewed Linux amd64 release")
    worker = Path(__file__).resolve().with_name("worker.py")
    with tempfile.TemporaryDirectory(prefix="f1-nats-subjects-") as directory:
        staging = Path(directory)
        executable = staging / "nats-server"
        executable.write_bytes(server)
        executable.chmod(0o500)
        fixture = staging / "fixture.json"
        fixture.write_bytes(data)
        result = subprocess.run(
            [*sandbox_options(), "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
             "--ro-bind", str(worker), "/worker.py", "--ro-bind", str(fixture), "/fixture.json",
             "--ro-bind", str(executable), "/tool/nats-server", "--dev", "/dev", "--tmpfs", "/tmp",
             "--setenv", "HOME", "/nonexistent", "--setenv", "LC_ALL", "C.UTF-8", "--chdir", "/tmp",
             "--", "/usr/bin/python3.13", "-I", "-S", "-B", "/worker.py"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=10,
            env={"PATH": "/usr/bin:/bin"},
        )
    if result.returncode not in (0, 1) or not result.stdout or result.stderr:
        raise ValueError("isolated NATS fixture was refused or could not complete")
    report = json.loads(result.stdout)
    if report.get("matched") is not (result.returncode == 0):
        raise ValueError("isolated worker returned an inconsistent verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path, help="directory containing verified nats-server")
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
