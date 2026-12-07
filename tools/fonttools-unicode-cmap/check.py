"""Check required Unicode code points in one independently scoped TrueType cmap."""

import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


WHEEL_SHA256 = "20e9dfac71694d9eeae48bb53c877bdf43b914794d69a769940728a1929cc835"
WHEEL_LIMIT = 8 * 1024 * 1024
FONT_LIMIT = 512 * 1024
POINT = re.compile(r"U\+([0-9A-Fa-f]{4,6})")
PACKAGES = (
    "fontTools/config/",
    "fontTools/encodings/",
    "fontTools/misc/",
    "fontTools/pens/",
    "fontTools/unicodedata/",
)
FILES = {
    "fontTools/__init__.py",
    "fontTools/unicode.py",
    "fontTools/ttLib/__init__.py",
    "fontTools/ttLib/ttFont.py",
    "fontTools/ttLib/ttGlyphSet.py",
    "fontTools/ttLib/ttCollection.py",
    "fontTools/ttLib/sfnt.py",
    "fontTools/ttLib/tables/__init__.py",
    "fontTools/ttLib/tables/DefaultTable.py",
    "fontTools/ttLib/tables/D_S_I_G_.py",
    "fontTools/ttLib/tables/_c_m_a_p.py",
}


def read_regular(path, cap):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected an independently stored regular file")
        data = stream.read(cap + 1)
    if len(data) > cap:
        raise ValueError("file exceeds the byte limit")
    return data


def codepoints(required):
    result = []
    for value in required:
        match = POINT.fullmatch(value)
        if match is None:
            raise ValueError("code points must use U+ notation")
        point = int(match[1], 16)
        if point > 0x10FFFF or 0xD800 <= point <= 0xDFFF:
            raise ValueError("required value is not a Unicode scalar")
        result.append(point)
    if not 1 <= len(result) <= 64 or len(set(result)) != len(result):
        raise ValueError("supply one to 64 distinct Unicode scalar values")
    return sorted(result)


def stage(content, runtime):
    if hashlib.sha256(content).hexdigest() != WHEEL_SHA256:
        raise ValueError("fontTools wheel does not match the reviewed bytes")
    with ZipFile(BytesIO(content)) as wheel:
        for record in wheel.infolist():
            name = record.filename
            if name not in FILES and not (name.startswith(PACKAGES) and name.endswith(".py")):
                continue
            if ".." in PurePosixPath(name).parts or stat.S_ISLNK(record.external_attr >> 16):
                raise ValueError("wheel contains an unsafe selected path")
            path = runtime / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(wheel.read(record))


def base_interpreter():
    base = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    if base == Path("/") or not interpreter.is_relative_to(base) or not interpreter.is_file():
        raise ValueError("the base Python executable must be inside its base installation")
    launch_prefix = Path(sys.prefix).resolve(strict=True)
    if launch_prefix != base and launch_prefix.is_relative_to(base):
        raise ValueError("the base Python installation must not contain the active virtual environment")
    return base, interpreter


def run(wheel, data, points):
    prefix, python = base_interpreter()
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-cmap-") as directory:
        stage(read_regular(wheel, WHEEL_LIMIT), Path(directory))
        sandbox = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(prefix), str(prefix),
        ]
        sandbox.extend((
            "--ro-bind", directory, "/runtime", "--ro-bind", str(worker), "/worker.py",
            "--chdir", "/tmp", "--setenv", "HOME", "/tmp",
            str(python), "-I", "-S", "-B", "/worker.py", *(f"{point:X}" for point in points),
        ))
        completed = subprocess.run(sandbox, input=data, capture_output=True, timeout=15, check=False)
    if completed.returncode not in (0, 1, 2) or not completed.stdout:
        raise ValueError(f"isolated fontTools cmap reader failed to return a report (exit {completed.returncode})")
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError("isolated fontTools cmap reader returned invalid JSON") from error
    if not isinstance(report, dict):
        raise ValueError("isolated fontTools cmap reader returned an invalid report")
    return completed.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--font", required=True, type=Path)
    parser.add_argument("--require", action="append", required=True)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        source = (workspace / args.font).resolve(strict=True)
        if args.font.is_absolute() or not source.is_relative_to(workspace) or source.suffix != ".ttf":
            raise ValueError("expected a relative TrueType .ttf file in the authorized workspace")
        result, report = run(args.wheel, read_regular(source, FONT_LIMIT), codepoints(args.require))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        result, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report))
    return result


if __name__ == "__main__":
    sys.exit(main())
