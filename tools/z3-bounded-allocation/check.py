"""Check the expected satisfiability of one bounded synthetic allocation fixture."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


VERSION = "5.5.0.0"
WHEEL_BYTES = 40_323_314
WHEEL_SHA256 = "fd14a8733748c4e5a6f8aa458ab592753436c97ee0900a17bcfd6f618bc7d060"
CPYTHON_SHA256 = "fa67443527ed9647f760d807e2a38f26340757123e643c4639cf273ed15d5ea7"
INPUT_LIMIT = 4096
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def read_regular(path, limit, directory=None):
    with os.fdopen(os.open(path, FILE_FLAGS, dir_fd=directory), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 1 <= info.st_size <= limit:
            raise ValueError("expected a separately stored regular file within its byte limit")
        data = source.read(limit + 1)
    if not 1 <= len(data) <= limit:
        raise ValueError("file is empty or exceeds its byte limit")
    return data


def read_fixture(workspace, entry):
    if entry.suffix != ".json" or entry.is_absolute() or ".." in entry.parts:
        raise ValueError("expected a relative JSON fixture under the authorized workspace")
    directory = os.open(workspace, DIR_FLAGS)
    try:
        for part in entry.parts[:-1]:
            child = os.open(part, DIR_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
        return read_regular(entry.name, INPUT_LIMIT, directory)
    finally:
        os.close(directory)


def reviewed_interpreter():
    prefix = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if not interpreter.is_relative_to(prefix) or prefix in (Path("/"), Path("/usr")):
        raise ValueError("expected the reviewed isolated CPython prefix")
    with interpreter.open("rb") as executable:
        if hashlib.file_digest(executable, "sha256").hexdigest() != CPYTHON_SHA256:
            raise ValueError("interpreter does not match the reviewed CPython executable")
    return prefix, interpreter


def run_solver(wheel, raw):
    artifact = read_regular(wheel, WHEEL_BYTES)
    if len(artifact) != WHEEL_BYTES or hashlib.sha256(artifact).hexdigest() != WHEEL_SHA256:
        raise ValueError("wheel digest does not match the reviewed solver")
    prefix, interpreter = reviewed_interpreter()
    worker = Path(__file__).resolve().with_name("worker.py")
    with os.fdopen(os.memfd_create("f1-z3-wheel"), "w+b") as staged:
        staged.write(artifact)
        staged.seek(0)
        fd = staged.fileno()
        command = [
            "/usr/bin/prlimit", "--cpu=5:5", "--as=536870912:536870912",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(prefix), str(prefix), "--ro-bind-data", str(fd), "/tool/z3.whl",
            "--ro-bind", str(worker), "/tool/worker.py", "--tmpfs", "/stage", "--proc", "/proc",
            "--remount-ro", "/", "--setenv", "HOME", "/stage", "--setenv", "F1_Z3_PARENT_NETNS",
            os.readlink("/proc/self/ns/net"), "--chdir", "/stage",
            "--", str(interpreter), "-I", "-S", "-B", "/tool/worker.py",
        ]
        result = subprocess.run(command, input=raw, capture_output=True, pass_fds=(fd,), check=False,
                                timeout=9, env={"PATH": "/usr/bin:/bin"})
    if result.returncode == 2 and not result.stdout and not result.stderr:
        raise ValueError("fixture requires bounded integer demands and capacities plus sat or unsat")
    if result.returncode or result.stderr or not 1 <= len(result.stdout) <= 1024:
        raise ValueError("isolated solver did not return a conclusive bounded report")
    report = json.loads(result.stdout)
    expected_fields = {"version", "expected", "actual", "items", "bins", "witness_validated"}
    if (not isinstance(report, dict) or set(report) != expected_fields or report["version"] != VERSION
            or report["expected"] not in ("sat", "unsat") or report["actual"] not in ("sat", "unsat")
            or type(report["items"]) is not int or not 1 <= report["items"] <= 8
            or type(report["bins"]) is not int or not 1 <= report["bins"] <= 4
            or report["witness_validated"] is not (report["actual"] == "sat")):
        raise ValueError("isolated solver report failed validation")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    try:
        raw = read_fixture(args.workspace.resolve(strict=True), args.fixture)
        report = run_solver(args.wheel, raw)
    except (OSError, subprocess.TimeoutExpired):
        report = {"status": "refused", "reason": "could not read the scoped input or run the isolated solver"}
        code = 2
    except ValueError as error:
        report = {"status": "refused", "reason": str(error)}
        code = 2
    else:
        matches = report["expected"] == report["actual"]
        report["status"] = "matched" if matches else "allocation-mismatch"
        code = int(not matches)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
