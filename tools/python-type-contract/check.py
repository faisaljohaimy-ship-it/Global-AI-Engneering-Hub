"""Use the reviewed ty binary to check one isolated annotated Python file."""

import argparse
from contextlib import contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory


VERSION = "1.1.0"
BINARY_BYTES = 41178560
BINARY_SHA256 = "278edcb28c25aac7c4ec940a985cf8cf0845c2c163f8bc8f648f150380366331"
MAX_SOURCE = 64 * 1024
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def open_without_links(path):
    path = path.absolute()
    if len(path.parts) < 2 or ".." in path.parts:
        raise ValueError("expected an explicit file path without parent traversal")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, directory_flags)
    try:
        for component in path.parts[1:-1]:
            child = os.open(component, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        return os.fdopen(os.open(path.name, FLAGS, dir_fd=parent), "rb")
    finally:
        os.close(parent)


@contextmanager
def verified_binary(path):
    with open_without_links(path) as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != BINARY_BYTES:
            raise ValueError("expected the verified Linux x86_64 ty 1.1.0 binary")
        read_only_mount = os.fstatvfs(file.fileno()).f_flag & os.ST_RDONLY
        if info.st_mode & 0o022 or (info.st_mode & 0o200 and not read_only_mount):
            raise ValueError("the ty executable must be read-only")
        if file_digest(file, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("expected the verified Linux x86_64 ty 1.1.0 binary")
        yield file.fileno()


def source_bytes(workspace, filename):
    workspace = workspace.absolute()
    source = workspace / filename
    if not source.is_relative_to(workspace) or ".." in source.parts:
        raise ValueError("source is outside the authorized workspace")
    if source.suffix not in (".py", ".pyi"):
        raise ValueError("expected a regular .py or .pyi file up to 64 KiB")
    with open_without_links(source) as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SOURCE:
            raise ValueError("expected a regular .py or .pyi file up to 64 KiB")
        if info.st_mode & 0o022:
            raise ValueError("source must not be group- or world-writable")
        content = file.read(MAX_SOURCE + 1)
    if len(content) > MAX_SOURCE:
        raise ValueError("source grew beyond 64 KiB")
    return source.suffix, content


def check(binary_fd, suffix, content):
    with TemporaryDirectory(prefix="gaie-ty-") as folder:
        root = Path(folder)
        env_dir = root / "environment"
        (env_dir / "lib/python3.12/site-packages").mkdir(parents=True)
        (env_dir / "home").mkdir()
        (env_dir / "pyvenv.cfg").write_text(
            f"home = {env_dir / 'home'}\nversion = 3.12.0\ninclude-system-site-packages = false\n",
            encoding="utf-8",
        )
        config = root / "ty.toml"
        config.write_text('[environment]\npython-version = "3.12"\npython-platform = "linux"\n', encoding="utf-8")
        source = root / ("contract" + suffix)
        source.write_bytes(content)
        result = subprocess.run(
            [f"/proc/self/fd/{binary_fd}", "check", "--project", root, "--python", env_dir, "--config-file", config,
             "--no-respect-ignore-files", "--output-format", "gitlab", "--color", "never", source],
            cwd=root, env={"HOME": folder, "XDG_CONFIG_HOME": folder, "LANG": "C.UTF-8"},
            pass_fds=(binary_fd,), capture_output=True, text=True, timeout=8, check=False,
        )
    if result.returncode not in (0, 1):
        raise ValueError("ty could not analyze the isolated file")
    diagnostics = json.loads(result.stdout)
    if not isinstance(diagnostics, list):
        raise ValueError("unexpected ty diagnostics format")
    output = []
    for diagnostic in diagnostics[:32]:
        point = diagnostic["location"]["positions"]["begin"]
        output.append({"rule": diagnostic["check_name"], "line": point["line"], "column": point["column"]})
    return result.returncode, {"version": VERSION, "diagnostic_count": len(diagnostics), "diagnostics": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        suffix, content = source_bytes(args.workspace, args.file)
        with verified_binary(args.binary) as binary_fd:
            code, report = check(binary_fd, suffix, content)
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
