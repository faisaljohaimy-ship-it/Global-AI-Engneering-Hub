"""Verify one bounded Rich plain-text table width contract."""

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
WHEELS = {
    "markdown_it_py-4.3.0-py3-none-any.whl": "7aa1511a46c39138de78d9eba92ce47e63124d8003fc98b3a351909e04239efa",
    "mdurl-0.1.2-py3-none-any.whl": "84008a41e51615a49fc9966191ff91509e3c40b939176e643fd50a5c2196b8f8",
    "pygments-2.21.0-py3-none-any.whl": "2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9",
    "rich-15.0.0-py3-none-any.whl": "33bd4ef74232fb73fe9279a257718407f169c09b78a87ad3d296f548e27de0bb",
}


def snapshot(root, relative, limit):
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("Expected a selected file relative to its approved root")
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(root.resolve(strict=True), flags)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        leaf = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(leaf, "rb") as handle:
            metadata = os.fstat(handle.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise ValueError("Expected an independently stored regular file")
            contents = handle.read(limit + 1)
    finally:
        os.close(directory)
    if len(contents) > limit:
        raise ValueError("Selected file exceeds its byte limit")
    return contents


def run(args):
    if args.contract.suffix != ".json":
        raise ValueError("Expected a relative JSON contract")
    data = snapshot(args.workspace, args.contract, 65536)
    if hashlib.sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-rich-table-") as temporary:
        wheels = Path(temporary)
        for name, digest in WHEELS.items():
            contents = snapshot(args.wheels, Path(name), 2 * 1024 * 1024)
            if hashlib.sha256(contents).hexdigest() != digest:
                raise ValueError(f"Unreviewed wheel bytes for {name}")
            (wheels / name).write_bytes(contents)
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(wheels), "/wheels", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py", *WHEELS,
        ]
        result = subprocess.run(command, input=data, capture_output=True, timeout=10, check=False,
                                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise ValueError(f"Isolated table renderer returned no report (exit {result.returncode})")
    return result.returncode, json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("wheels", "workspace", "contract"):
        parser.add_argument("--" + option, type=Path, required=True)
    try:
        code, report = run(parser.parse_args())
    except OSError:
        code, report = 2, {"status": "refused", "reason": "Could not open a scoped file or start the worker"}
    except subprocess.TimeoutExpired:
        code, report = 2, {"status": "refused", "reason": "Isolated table renderer exceeded its time limit"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
