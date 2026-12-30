"""Convert one authorized HTML snapshot using only the pinned MarkItDown HTML component."""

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


MAX_INPUT = 128 * 1024
MAX_ARTIFACT = 4 * 1024 * 1024
COMPONENT = (
    "markitdown/_base_converter.py",
    "markitdown/_stream_info.py",
    "markitdown/converters/_html_converter.py",
    "markitdown/converters/_markdownify.py",
)


def read_html(workspace, source):
    path = (workspace / source).resolve(strict=True)
    if source.is_absolute() or not path.is_relative_to(workspace) or path.suffix not in {".htm", ".html"}:
        raise ValueError("expected an authorized relative HTML source file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("HTML source must be a regular file")
        data = handle.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT:
        raise ValueError("HTML source exceeds 128 KiB")
    data.decode("utf-8")
    return data


def verified_artifact(directory, pin):
    name = pin["filename"]
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"refused linked or irregular bundle artifact: {name}")
        content = stream.read(MAX_ARTIFACT + 1)
    if len(content) > MAX_ARTIFACT or hashlib.sha256(content).hexdigest() != pin["sha256"]:
        raise ValueError(f"bundle artifact does not match reviewed bytes: {name}")
    return content


def checked_wheel(content):
    with ZipFile(BytesIO(content)) as wheel:
        for entry in wheel.infolist():
            if entry.filename.endswith((".pth", ".so", ".pyd", ".dylib")) or stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("wheel contains executable startup files or linked entries")
    return content


def stage(install, workspace):
    pins = json.loads(Path(__file__).resolve().with_name("wheel-pins.json").read_bytes())
    expected = {pin["filename"] for pin in (pins["source"], pins["license"], *pins["dependencies"])}
    folder = os.open(install, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if set(os.listdir(folder)) != expected:
            raise ValueError("bundle does not contain exactly the reviewed artifact names")
        verified_artifact(folder, pins["license"])
        source = checked_wheel(verified_artifact(folder, pins["source"]))
        converter = workspace / "converter"
        dependencies = workspace / "deps"
        dependencies.mkdir()
        with ZipFile(BytesIO(source)) as wheel:
            for name in COMPONENT:
                path = converter / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(wheel.read(name))
        for index, pin in enumerate(pins["dependencies"]):
            wheel = checked_wheel(verified_artifact(folder, pin))
            (dependencies / f"{index}.whl").write_bytes(wheel)
    finally:
        os.close(folder)


def convert(install, data):
    worker = Path(__file__).resolve().with_name("worker.py")
    python = Path(sys.executable).resolve(strict=True)
    prefix = Path(sys.base_prefix).resolve(strict=True)
    with TemporaryDirectory(prefix="f1-markitdown-") as temporary:
        selected = Path(temporary)
        stage(install, selected)
        sandbox = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        ]
        if not prefix.is_relative_to(Path("/usr")):
            sandbox.extend(("--ro-bind", str(prefix), str(prefix)))
        sandbox.extend((
            "--ro-bind", str(worker), "/worker.py", "--ro-bind", str(selected), "/bundle",
            "--chdir", "/tmp", "--setenv", "HOME", "/tmp",
            str(python), "-I", "-S", "-B", "/worker.py",
        ))
        completed = subprocess.run(sandbox, input=data, capture_output=True, timeout=25, check=False)
    if completed.returncode not in (0, 1, 2):
        raise ValueError("the isolated HTML converter failed")
    return completed.returncode, json.loads(completed.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--tool-root", required=True, type=Path)
    args = parser.parse_args()
    try:
        data = read_html(args.workspace.resolve(strict=True), args.source)
        code, result = convert(args.tool_root.resolve(strict=True), data)
    except UnicodeError:
        code, result = 2, {"status": "refused", "reason": "HTML source must be UTF-8"}
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, result = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
