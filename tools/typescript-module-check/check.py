"""Check TypeScript types in one authorized standalone module."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
import tempfile


VERSION = "7.0.2"
ARCHIVE_BYTES = 9_669_334
ARCHIVE_SHA256 = "7ecad6f67377e831856367ab062ef394f21506a611405bf8ac0ff039348637d3"
DIAGNOSTIC = re.compile(r"(?m)^.*?\((\d+),(\d+)\): error (TS[0-9]+): ([^\r\n]+)")
FIRST_LINE = re.compile(r"^\ufeff?(?:#![^\r\n\u2028\u2029]*)?")
LEADING_TRIVIA = re.compile(r"[\s\ufeff]+|//[^\r\n\u2028\u2029]*|/\*[\s\S]*?\*/")
OPT_OUT = re.compile(r"(?i)^/{2,3}[ \t]*@ts-nocheck\b")


def disables_checking(text):
    position = FIRST_LINE.match(text).end()
    while trivia := LEADING_TRIVIA.match(text, position):
        if OPT_OUT.match(trivia.group()):
            return True
        position = trivia.end()
    return False


def bounded(path, maximum):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= maximum:
            raise ValueError("expected a bounded regular file")
        data = handle.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("input exceeds its byte limit")
    return data


def unpack_compiler(archive, folder):
    contents = bounded(archive, ARCHIVE_BYTES)
    if len(contents) != ARCHIVE_BYTES or sha256(contents).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("archive does not match the reviewed TypeScript Linux x86_64 distribution")
    with tarfile.open(fileobj=BytesIO(contents), mode="r:gz") as package:
        members = [
            info for info in package if info.isfile()
            and PurePosixPath(info.name).parent == PurePosixPath("package/lib")
            and (PurePosixPath(info.name).name == "tsc" or info.name.endswith(".d.ts"))
        ]
        package.extractall(folder, members=members, filter="data")
    return folder / "package" / "lib"


def check(archive, workspace, entry):
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or source.suffix != ".ts" or source.name.endswith(".d.ts"):
        raise ValueError("entry must be a TypeScript implementation file inside the authorized workspace")
    contents = bounded(source, 64 * 1024)
    if b"\0" in contents or disables_checking(contents.decode("utf-8")):
        raise ValueError("module must not contain NUL bytes or a file-wide type-check opt-out")
    with tempfile.TemporaryDirectory(prefix="f1-tsc-module-") as scratch:
        folder = Path(scratch)
        lib = unpack_compiler(archive, folder)
        snapshot = folder / "main.ts"
        snapshot.write_bytes(contents)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--setenv", "GOMAXPROCS", "2", "--ro-bind", str(lib), "/tool/lib",
            "--ro-bind", str(snapshot), "/input/main.ts", "--dir", "/empty-types", "--chdir", "/input",
            "/tool/lib/tsc", "--ignoreConfig", "--noEmit", "--strict", "--pretty", "false",
            "--noResolve", "--typeRoots", "/empty-types", "--target", "es2022",
            "--module", "esnext", "--moduleDetection", "force", "--moduleResolution", "bundler",
            "--lib", "es2022", "/input/main.ts",
        ]
        run = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=15, check=False)
    messages = [
        {"line": int(line), "column": int(column), "code": code, "message": message}
        for line, column, code, message in DIAGNOSTIC.findall(run.stdout + run.stderr)
    ]
    if run.returncode not in {0, 1, 2} or (run.returncode and not messages):
        raise ValueError(f"the isolated TypeScript compiler failed (exit {run.returncode})")
    return {"version": VERSION, "findings": len(messages), "diagnostics": messages[:100]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path, help="pinned TypeScript Linux x64 tarball")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = check(args.archive, args.workspace.resolve(strict=True), args.entry)
    except (OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = result["findings"] == 0
    print(json.dumps({"status": "passed" if passed else "type-findings", **result}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
