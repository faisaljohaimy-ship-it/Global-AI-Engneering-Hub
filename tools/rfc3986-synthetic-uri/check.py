"""Check one approved synthetic URI fixture using an exact offline RFC3986 wheel."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEEL = "rfc3986-2.0.0-py2.py3-none-any.whl"
WHEEL_SHA256 = "50b1502b60e289cb37883f3dfd34532b8873c7de9f49bb546641ce9cbd256ebd"


def scoped_bytes(workspace, relative, limit):
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("Expected a relative file beneath the approved root")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(workspace, directory_flags)
    try:
        for component in relative.parts[:-1]:
            child = os.open(component, directory_flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        leaf_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(relative.name, leaf_flags, dir_fd=descriptor), "rb") as handle:
            metadata = os.fstat(handle.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_size > limit:
                raise ValueError("Expected a bounded single-link regular file")
            data = handle.read(limit + 1)
    finally:
        os.close(descriptor)
    if len(data) > limit:
        raise ValueError("Selected file exceeds its byte limit")
    return data


def run(arguments):
    if arguments.fixture.suffix != ".json":
        raise ValueError("Expected one relative JSON fixture")
    fixture = scoped_bytes(arguments.workspace, arguments.fixture, 2048)
    wheel = scoped_bytes(arguments.wheels, Path(WHEEL), 65536)
    if hashlib.sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Expected the exact reviewed RFC3986 wheel")
    if hashlib.sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")

    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-rfc3986-") as temporary:
        artifact = Path(temporary, WHEEL)
        artifact.write_bytes(wheel)
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--clearenv", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--chdir", "/tmp", "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(artifact), f"/{WHEEL}", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py", f"/{WHEEL}",
        ]
        result = subprocess.run(command, input=fixture, capture_output=True, check=False, timeout=8,
                                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise ValueError("Isolated URI checker did not return a valid report")
    return result.returncode, json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("wheels", "workspace", "fixture"):
        parser.add_argument(f"--{option}", required=True, type=Path)
    try:
        code, report = run(parser.parse_args())
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Scoped input or offline sandbox unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
