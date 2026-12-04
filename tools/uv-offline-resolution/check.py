"""Resolve exact Python pins offline against an authorized pure-wheel collection."""

import argparse
from email.parser import BytesParser
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


VERSION = "0.13.13"
BINARY_BYTES = 45_009_496
BINARY_SHA256 = "fa55e76764dec9d59abec08361c034f6a01ee614bdc65c593e90efffc4a38233"
PIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}==[0-9]+(?:\.[0-9]+){1,3}")
WHEEL_NAME = re.compile(r"([A-Za-z0-9_]{1,64}-[0-9]+(?:\.[0-9]+){1,3})-py3-none-any\.whl")


def inside(workspace, entry):
    if entry.is_absolute():
        raise ValueError("inputs must be relative to the authorized workspace")
    path = (workspace / entry).resolve(strict=True)
    if not path.is_relative_to(workspace):
        raise ValueError("inputs must be inside the authorized workspace")
    return path


def requirements(source):
    if not source.is_file() or source.suffix not in {".in", ".txt"}:
        raise ValueError("requirements must be an authorized .in or .txt file")
    with source.open("rb") as handle:
        data = handle.read(16 * 1024 + 1)
    if len(data) > 16 * 1024:
        raise ValueError("requirements file exceeds 16 KiB")
    pins = [line.partition("#")[0].strip() for line in data.decode("utf-8").splitlines()]
    pins = [pin for pin in pins if pin]
    if not 1 <= len(pins) <= 32 or not all(PIN.fullmatch(pin) for pin in pins):
        raise ValueError("requirements must contain 1–32 exact name==numeric-version pins")
    return "\n".join(pins) + "\n"


def approved_wheels(folder):
    paths = sorted(folder.iterdir())
    if not 1 <= len(paths) <= 32:
        raise ValueError("wheel collection must contain 1–32 pure wheels")
    for path in paths:
        name = WHEEL_NAME.fullmatch(path.name)
        if path.is_symlink() or not path.is_file() or not name or path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("wheel collection must contain only bounded py3-none-any wheel files")
        with ZipFile(path) as wheel:
            members = wheel.infolist()
            if len({member.filename for member in members}) != len(members):
                raise ValueError("wheel contains duplicate archive member names")
            if any(member.compress_type not in {ZIP_STORED, ZIP_DEFLATED} or member.flag_bits & 1
                   for member in members):
                raise ValueError("wheel archive members must use plain storage or deflate")
            info = wheel.getinfo(f"{name[1]}.dist-info/METADATA")
            if info.file_size > 64 * 1024:
                raise ValueError("wheel metadata exceeds 64 KiB")
            metadata = BytesParser().parsebytes(wheel.read(info), headersonly=True)
            if any("@" in dependency for dependency in metadata.get_all("Requires-Dist", [])):
                raise ValueError("direct dependency references are outside the offline wheel scope")
    return paths


def reviewed_binary(path):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError("uv executable must not be a symbolic link") from None
        raise
    with os.fdopen(descriptor, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != BINARY_BYTES:
            raise ValueError("uv executable must be a regular file of the reviewed size")
        contents = handle.read(BINARY_BYTES + 1)
    if len(contents) != BINARY_BYTES or sha256(contents).hexdigest() != BINARY_SHA256:
        raise ValueError("uv executable does not match the reviewed Linux x86_64 release")
    return contents


def base_interpreter():
    base = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if base == Path("/") or not interpreter.is_relative_to(base) or not interpreter.is_file():
        raise ValueError("the base Python executable must be inside its base installation")
    launch_prefix = Path(sys.prefix).resolve(strict=True)
    if launch_prefix != base and launch_prefix.is_relative_to(base):
        raise ValueError("the base Python installation must not contain the active virtual environment")
    return base, interpreter


def resolve(binary, wheelhouse, pins):
    contents = reviewed_binary(binary)
    base, interpreter = base_interpreter()
    mounts = []
    for path in approved_wheels(wheelhouse):
        mounts.extend(["--ro-bind", str(path), f"/wheels/{path.name}"])
    with tempfile.TemporaryFile() as snapshot:
        # Copy only verified bytes. Bubblewrap mounts the snapshot read-only from this descriptor.
        snapshot.write(contents)
        snapshot.seek(0)
        descriptor = snapshot.fileno()
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(base), str(base),
            "--perms", "0555", "--ro-bind-data", str(descriptor), "/tool/uv",
            *mounts,
            "/tool/uv", "--offline", "--no-config", "--no-cache", "--no-python-downloads",
            "pip", "compile", "--no-index", "--no-build", "--no-header", "--no-annotate",
            "--find-links", "/wheels", "--python", str(interpreter), "-",
        ]
        run = subprocess.run(command, cwd="/", input=pins, capture_output=True, text=True,
                             timeout=20, check=False, pass_fds=(descriptor,))
    if run.returncode == 1 and "No solution found" in run.stderr:
        return 1, {"status": "no-solution", "version": VERSION}
    if run.returncode:
        raise ValueError(f"the isolated uv resolver failed (exit {run.returncode})")
    selected = sorted(line.strip() for line in run.stdout.splitlines() if line.strip())
    if not selected or not all(PIN.fullmatch(pin) for pin in selected):
        raise ValueError("uv returned an unexpected local pin list")
    return 0, {"status": "passed", "version": VERSION, "pins": selected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--requirements", required=True, type=Path)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        pins = requirements(inside(workspace, args.requirements))
        code, result = resolve(args.binary, inside(workspace, args.wheelhouse), pins)
    except (BadZipFile, KeyError, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
