"""Check one bounded synthetic contract with pinned Draft 2020-12 jsonschema."""

import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


PYTHON = "/usr/bin/python3.13"
PYTHON_SHA256 = "889c603f0d17cb54060951bcf4c4f9b8c9ebd9e52b392c70209bbb9755d797d9"
RPDS_WHEEL = "rpds_py-2026.9.1-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
WHEELS = {
    "jsonschema-4.26.0-py3-none-any.whl": "d489f15263b8d200f8387e64b4c3a75f06629559fb73deb8fdfb525f2dab50ce",
    "jsonschema_specifications-2025.9.1-py3-none-any.whl": "98802fee3a11ee76ecaca44429fda8a41bff98b00a0f2838151b113f210cc6fe",
    "referencing-0.37.0-py3-none-any.whl": "381329a9f99628c9069361716891d34ad94af76e461dcb0335825aecc7692231",
    "attrs-26.1.0-py3-none-any.whl": "c647aa4a12dfbad9333ca4e71fe62ddc36f4e63b2d260a37a8b83d2f043ac309",
    RPDS_WHEEL: "7868b85224291c6cb6759f9b5adb9745f486d226f62b16a614dd5a2a5ab2b35b",
}
NATIVE_FILES = ("__init__.py", "rpds.cpython-313-x86_64-linux-gnu.so")


def snapshot(root, relative, limit):
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("Expected a selected file relative to its approved root")
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(root.absolute(), flags)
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


def stage_dependencies(selected_wheels, isolated):
    wheels = isolated / "wheels"
    wheels.mkdir()
    for name, digest in WHEELS.items():
        contents = snapshot(selected_wheels, Path(name), 1024 * 1024)
        if hashlib.sha256(contents).hexdigest() != digest:
            raise ValueError(f"Unreviewed wheel bytes for {name}")
        (wheels / name).write_bytes(contents)

    native_package = isolated / "native" / "rpds"
    native_package.mkdir(parents=True)
    with ZipFile(BytesIO((wheels / RPDS_WHEEL).read_bytes())) as archive:
        for name in NATIVE_FILES:
            (native_package / name).write_bytes(archive.read(f"rpds/{name}"))


def run(args):
    if args.contract.suffix != ".json":
        raise ValueError("Expected a relative JSON contract")
    data = snapshot(args.workspace, args.contract, 8192)
    if hashlib.sha256(Path(PYTHON).read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Expected the reviewed CPython binary")
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-jsonschema-") as temporary:
        isolated = Path(temporary)
        stage_dependencies(args.wheels, isolated)
        command = [
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", PYTHON, PYTHON, "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
            "--ro-bind", str(isolated / "wheels"), "/wheels",
            "--ro-bind", str(isolated / "native"), "/native",
            "--ro-bind", str(worker), "/worker.py",
            PYTHON, "-I", "-S", "-B", "/worker.py", *WHEELS,
        ]
        result = subprocess.run(command, input=data, capture_output=True, timeout=10, check=False,
                                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise ValueError(f"Isolated validator returned no report (exit {result.returncode})")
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
        code, report = 2, {"status": "refused", "reason": "Isolated validator exceeded its time limit"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
