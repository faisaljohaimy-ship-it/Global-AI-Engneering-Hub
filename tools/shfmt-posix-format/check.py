"""Compare one authorized shell fixture with its pinned POSIX formatting."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryFile


VERSION = "3.15.0"
BINARY_BYTES = 3_682_464
BINARY_SHA256 = "f2492d84c0608cccadabf7b1f94f0b669352f17c5d19ecac5f1418b6835f5e41"
SCRIPT_LIMIT = 64 * 1024
OUTPUT_LIMIT = 512 * 1024


def read_regular(path, limit, directory=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags, dir_fd=directory), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("expected an independently stored regular file")
        contents = handle.read(limit + 1)
    if not 1 <= len(contents) <= limit:
        raise ValueError("input is empty or exceeds its byte limit")
    return contents


def read_script(workspace, entry):
    if entry.is_absolute() or not entry.parts or ".." in entry.parts:
        raise ValueError("expected a relative shell fixture under the authorized workspace")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(workspace, directory_flags)
    try:
        for part in entry.parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        contents = read_regular(entry.name, SCRIPT_LIMIT, directory)
    finally:
        os.close(directory)
    contents.decode("utf-8")
    if b"\0" in contents:
        raise ValueError("shell fixture must be UTF-8 without NUL bytes")
    return contents


def format_script(binary, script):
    artifact = read_regular(binary, BINARY_BYTES)
    if len(artifact) != BINARY_BYTES or hashlib.sha256(artifact).hexdigest() != BINARY_SHA256:
        raise ValueError("shfmt binary does not match the reviewed Linux amd64 release")
    with TemporaryFile() as payload, TemporaryFile() as output:
        payload.write(artifact)
        payload.seek(0)
        descriptor = payload.fileno()
        sandbox = [
            "/usr/bin/prlimit", "--cpu=4:4", "--fsize=4194304:4194304",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--perms", "0555", "--ro-bind-data", str(descriptor), "/tool/shfmt", "--chdir", "/",
            "--", "/tool/shfmt", "-ln", "posix", "-i", "2",
        ]
        result = subprocess.run(
            sandbox, input=script, stdout=output, stderr=subprocess.DEVNULL, timeout=8,
            check=False, pass_fds=(descriptor,), env={"PATH": "/usr/bin:/bin"},
        )
        if result.returncode:
            raise ValueError("isolated shfmt did not produce valid POSIX shell formatting")
        output.seek(0)
        formatted = output.read(OUTPUT_LIMIT)
    if len(formatted) == OUTPUT_LIMIT:
        raise ValueError("formatted data reached the output byte limit")
    return formatted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shfmt", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--script", type=Path, required=True)
    args = parser.parse_args()
    try:
        source = read_script(args.workspace.resolve(strict=True), args.script)
        formatted = format_script(args.shfmt, source)
    except (OSError, subprocess.TimeoutExpired):
        print(json.dumps({"status": "refused", "reason": "could not read the authorized input or run shfmt in isolation"}))
        return 2
    except UnicodeDecodeError:
        print(json.dumps({"status": "refused", "reason": "shell fixture must be UTF-8 without NUL bytes"}))
        return 2
    except ValueError as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        return 2
    matched = source == formatted
    print(json.dumps({"status": "matched" if matched else "formatting-mismatch",
                      "version": VERSION, "dialect": "posix", "indent_spaces": 2,
                      "input_bytes": len(source), "formatted_bytes": len(formatted)}))
    return int(not matched)


if __name__ == "__main__":
    raise SystemExit(main())
