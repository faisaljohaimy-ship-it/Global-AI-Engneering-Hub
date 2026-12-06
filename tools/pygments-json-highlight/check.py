"""Check how a pinned Pygments JSON lexer renders a bounded synthetic sample."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


WHEEL_SHA256 = "2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9"
WHEEL_LIMIT = 2 * 1024 * 1024
CONTRACT_LIMIT = 64 * 1024
PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"


def read_regular(path, limit, *, directory=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags, dir_fd=directory), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected one independently stored regular file")
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input exceeds its byte limit")
    return data


def read_contract(workspace, contract):
    if contract.is_absolute() or ".." in contract.parts or contract.suffix != ".json":
        raise ValueError("Expected a relative JSON contract in the authorized workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(workspace.resolve(strict=True), flags)
    try:
        for part in contract.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        return read_regular(contract.name, CONTRACT_LIMIT, directory=directory)
    finally:
        os.close(directory)


def run(args):
    data = read_contract(args.workspace, args.contract)
    wheel = read_regular(args.wheel, WHEEL_LIMIT)
    if hashlib.sha256(wheel).hexdigest() != WHEEL_SHA256:
        raise ValueError("Pygments wheel differs from the reviewed artifact")
    if hashlib.sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-pygments-") as temporary:
        fixed_wheel = Path(temporary) / "pygments.whl"
        fixed_wheel.write_bytes(wheel)
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(fixed_wheel), "/tool/pygments.whl", "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py",
        ]
        process = subprocess.run(command, input=data, capture_output=True, timeout=10, check=False,
                                 env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if process.returncode not in (0, 1, 2) or not process.stdout:
        raise ValueError(f"Isolated Pygments worker returned no report (exit {process.returncode})")
    return process.returncode, json.loads(process.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("wheel", "workspace", "contract"):
        parser.add_argument("--" + option, type=Path, required=True)
    try:
        code, report = run(parser.parse_args())
    except OSError:
        code, report = 2, {"status": "refused", "reason": "Could not open a scoped input or launch the worker"}
    except subprocess.TimeoutExpired:
        code, report = 2, {"status": "refused", "reason": "Isolated worker exceeded its time limit"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
