"""Run one authorized synthetic Croniter fixture in an isolated interpreter."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
WHEELS = {
    "croniter-7.0.0-py3-none-any.whl": "92090bce3cef195a037a46b78430c4cdd6250e90671d9d7dcd9e486147daaca4",
    "python_dateutil-4.0.0-py3-none-any.whl": "a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c",
    "tzdata-2026.6-py2.py3-none-any.whl": "0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec",
}
STATUS = ("matched", "recurrence-mismatch", "refused")


def scoped_bytes(root, name, bound):
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= bound:
                raise ValueError("Expected a bounded single-link regular file")
            data = source.read(bound + 1)
    finally:
        os.close(directory)
    if not 0 < len(data) <= bound:
        raise ValueError("Selected file is outside its byte bound")
    return data


def evaluate(args):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}\.json", args.fixture):
        raise ValueError("Select one JSON fixture directly below the approved root")
    data = scoped_bytes(args.workspace, args.fixture, 2048)
    if sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-croniter-") as temporary:
        staged = Path(temporary)
        for name, expected in WHEELS.items():
            wheel = scoped_bytes(args.wheels, name, 1024 * 1024)
            if sha256(wheel).hexdigest() != expected:
                raise ValueError(f"Expected exact reviewed wheel {name}")
            (staged / name).write_bytes(wheel)

        command = [
            "/usr/bin/prlimit", "--cpu=4:4", "--as=1073741824:1073741824",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(worker), "/worker.py", "--ro-bind", str(staged), "/wheels",
            "--remount-ro", "/", "--setenv", "HOME", "/nonexistent", "--chdir", "/",
            PYTHON, "-I", "-S", "-B", "/worker.py", *(f"/wheels/{name}" for name in WHEELS),
        ]
        result = subprocess.run(command, input=data, capture_output=True, check=False, timeout=8,
                                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if result.returncode not in (0, 1, 2) or result.stderr or not 0 < len(result.stdout) <= 4096:
        raise ValueError("Isolated recurrence check did not return a bounded verdict")
    report = json.loads(result.stdout)
    if report.get("status") != STATUS[result.returncode]:
        raise ValueError("Inconsistent recurrence verdict")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        code, report = evaluate(args)
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "Scoped input or offline sandbox unavailable"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
