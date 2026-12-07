"""Validate one authorized TOML snapshot using the pinned local Tombi CLI.

SPDX-License-Identifier: MIT
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


VERSION = "1.11.4"
BINARY_SHA256 = "9e13c08a3629910465451f5dbfe89423c30094ab2bf3f53419c3a58be6fff22b"
MAX_INPUT = 128 * 1024
MAX_BINARY = 32 * 1024 * 1024
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIRECTIVE = re.compile(rb"^[ \t]*#[ \t]*[:@]", re.MULTILINE)
SYNTAX = re.compile(r"syntax/[a-z0-9-]+")
TOML_11 = b'#:tombi toml-version = "v1.1.0"\n'


def read_regular(path, limit, *, directory=None):
    with os.fdopen(os.open(path, FLAGS, dir_fd=directory), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError("expected a regular file within its limit")
        contents = stream.read(limit + 1)
    if len(contents) > limit:
        raise ValueError("input exceeds its byte limit")
    return contents


def read_toml(workspace, file):
    if file.is_absolute() or ".." in file.parts or file.suffix != ".toml":
        raise ValueError("select one relative TOML file in the authorized workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for part in file.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        content = read_regular(file.name, MAX_INPUT, directory=directory)
    finally:
        os.close(directory)
    if content.startswith(b"\xef\xbb\xbf"):
        content = content[3:]
    if DIRECTIVE.search(content):
        raise ValueError("input configuration and schema directives are outside this check")
    content.decode("utf-8", errors="strict")
    return content


def check(binary, content, version):
    executable = read_regular(binary, MAX_BINARY)
    if sha256(executable).hexdigest() != BINARY_SHA256:
        raise ValueError("the executable does not match the reviewed Tombi release")
    prefix = TOML_11 if version == "1.1" else b""
    with TemporaryDirectory(prefix="f1-tombi-") as directory:
        staged = Path(directory) / "tombi"
        staged.write_bytes(executable)
        staged.chmod(0o500)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", str(staged), "/tombi", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
            "--", "/tombi", "lint", "--offline", "--no-cache", "-qq", "--diagnostics-format", "json",
            "--diagnostics-file", "/dev/stdout", "--stdin-filename", "/tmp/f1-snapshot.toml", "-",
        ]
        result = subprocess.run(command, input=prefix + content,
                                capture_output=True, timeout=15, check=False)
    if result.returncode not in (0, 1):
        raise ValueError("Tombi could not run in the isolated environment")
    diagnostics = json.loads(result.stdout)
    if not isinstance(diagnostics, list):
        raise ValueError("unexpected diagnostic format")
    findings = []
    for issue in diagnostics:
        code = issue["code"]
        if issue["level"] != "error" or not SYNTAX.fullmatch(code):
            continue
        mark = issue["range"]["start"]
        line, column = mark["line"] - bool(prefix), mark["column"]
        if line < 1 or column < 1:
            raise ValueError("unexpected diagnostic coordinates")
        findings.append({"code": code, "line": line, "column": column})
    if (result.returncode == 1) != bool(findings):
        raise ValueError("native exit was not an isolated syntax result")
    return {
        "status": "invalid" if findings else "passed",
        "version": VERSION, "toml_version": version,
        "diagnostic_count": len(findings), "diagnostics": findings[:32],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--tombi", type=Path, required=True)
    parser.add_argument("--toml-version", choices=("1.0", "1.1"), default="1.0")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        content = read_toml(args.workspace, args.file)
        report = check(args.tombi, content, args.toml_version)
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
        print(json.dumps({"status": "refused", "reason": "scope, native release, or syntax receipt refused"}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] == "invalid")


if __name__ == "__main__":
    raise SystemExit(main())
