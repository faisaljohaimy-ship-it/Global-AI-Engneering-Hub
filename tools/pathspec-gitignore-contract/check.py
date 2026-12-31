"""Verify expected GitIgnoreSpec decisions on explicit relative strings."""

import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


WHEEL_SHA256 = "a00ce642f577bf7f473932318056212bc4f8bfdf53128c78bbd5af0b9b20b189"
WHEEL_LIMIT = 512 * 1024
CONTRACT_LIMIT = 64 * 1024
MAX_ITEMS = 64


def read_regular(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected an independently stored regular file")
        content = handle.read(limit + 1)
    if len(content) > limit:
        raise ValueError("file exceeds its byte limit")
    return content


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def valid_text(value, limit):
    return isinstance(value, str) and len(value.encode("utf-8")) <= limit and all(
        ord(char) >= 32 and ord(char) != 127 for char in value
    )


def read_contract(path):
    document = json.loads(read_regular(path, CONTRACT_LIMIT), object_pairs_hook=unique_object)
    if not isinstance(document, dict) or set(document) != {"patterns", "expectations"}:
        raise ValueError("contract must contain patterns and expectations")
    patterns, cases = document["patterns"], document["expectations"]
    if not isinstance(patterns, list) or not 1 <= len(patterns) <= MAX_ITEMS:
        raise ValueError("supply one to 64 pattern lines")
    if any(not valid_text(pattern, 256) or ".." in pattern.removeprefix("!").split("/") for pattern in patterns):
        raise ValueError("patterns must be bounded single lines without parent traversal")
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_ITEMS:
        raise ValueError("supply one to 64 expected path decisions")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"path", "ignored"} or type(case["ignored"]) is not bool:
            raise ValueError("each expected decision requires a path and a boolean ignored value")
        relative = case["path"]
        if (not valid_text(relative, 512) or "\\" in relative or ":" in relative
                or any(part in ("", ".", "..") for part in relative.removesuffix("/").split("/"))):
            raise ValueError("expected canonical relative POSIX path strings")
        if relative in seen:
            raise ValueError("path expectations must be distinct")
        seen.add(relative)
    return json.dumps(document, ensure_ascii=False).encode("utf-8")


def reviewed_wheel(path):
    contents = read_regular(path, WHEEL_LIMIT)
    if hashlib.sha256(contents).hexdigest() != WHEEL_SHA256:
        raise ValueError("PathSpec wheel does not match the reviewed bytes")
    with ZipFile(BytesIO(contents)) as archive:
        if any(entry.filename.endswith((".pth", ".so", ".pyd")) or stat.S_ISLNK(entry.external_attr >> 16)
               for entry in archive.infolist()):
            raise ValueError("unapproved startup, native, or linked wheel entry")
    return contents


def base_interpreter():
    base = Path(sys.base_prefix).resolve(strict=True)
    interpreter = Path(sys._base_executable).resolve(strict=True)
    launch = Path(sys.prefix).resolve(strict=True)
    if base == Path("/") or not interpreter.is_relative_to(base) or not interpreter.is_file():
        raise ValueError("base Python executable must be inside its installation")
    if launch != base and launch.is_relative_to(base):
        raise ValueError("base Python installation must not contain the active virtual environment")
    return base, interpreter


def match(wheel, data):
    artifact = reviewed_wheel(wheel)
    base, interpreter = base_interpreter()
    worker = Path(__file__).resolve().with_name("worker.py")
    with TemporaryDirectory(prefix="f1-pathspec-") as directory:
        path = Path(directory) / "pathspec.whl"
        path.write_bytes(artifact)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
            "--ro-bind", str(base), str(base), "--ro-bind", str(path), "/tool/pathspec.whl",
            "--ro-bind", str(worker), "/worker.py", "--chdir", "/tmp", "--setenv", "HOME", "/tmp",
            str(interpreter), "-I", "-S", "-B", "/worker.py",
        ]
        completed = subprocess.run(command, input=data, capture_output=True, timeout=10, check=False)
    if completed.returncode not in (0, 1, 2) or not completed.stdout:
        raise ValueError(f"isolated PathSpec returned no report (exit {completed.returncode})")
    report = json.loads(completed.stdout)
    if not isinstance(report, dict):
        raise ValueError("isolated PathSpec returned an invalid report")
    return completed.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--contract", required=True, type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        path = (workspace / args.contract).resolve(strict=True)
        if args.contract.is_absolute() or not path.is_relative_to(workspace) or path.suffix != ".json":
            raise ValueError("expected a relative JSON contract in the authorized workspace")
        code, report = match(args.wheel, read_contract(path))
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
