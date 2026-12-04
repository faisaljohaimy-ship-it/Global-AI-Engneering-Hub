"""Validate a bounded Windows-1256 snapshot with Debian's pinned GNU iconv."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


RUNTIME_LOCK = Path(__file__).with_name("runtime-lock.json")
MAX_TEXT_BYTES = 32_768
NOFOLLOW = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
FILES = {
    "iconv": ("/runtime/iconv", "0555"),
    "ld-linux-x86-64.so.2": ("/runtime/loader", "0555"),
    "libc.so.6": ("/runtime/libc.so.6", "0444"),
    "CP1256.so": ("/runtime/gconv/CP1256.so", "0444"),
}


def read_regular(directory, name, limit):
    with os.fdopen(os.open(name, NOFOLLOW, dir_fd=directory), "rb") as source:
        details = os.fstat(source.fileno())
        if not stat.S_ISREG(details.st_mode) or not 0 < details.st_size <= limit:
            raise ValueError("expected a bounded regular file")
        content = source.read(limit + 1)
        if len(content) > limit:
            raise ValueError("file exceeds the input budget")
        return content


def open_directory(stack, path, parent=None):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, descriptor)
    return descriptor


def read_snapshot(workspace, relative):
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("expected a path within the authorized workspace")
    with ExitStack() as stack:
        parent = open_directory(stack, workspace.resolve(strict=True))
        for part in relative.parts[:-1]:
            parent = open_directory(stack, part, parent)
        return read_regular(parent, relative.name, MAX_TEXT_BYTES)


def sealed_mount(stack, content, target, mode):
    snapshot = stack.enter_context(tempfile.TemporaryFile())
    snapshot.write(content)
    snapshot.seek(0)
    descriptor = snapshot.fileno()
    return descriptor, ["--perms", mode, "--ro-bind-data", str(descriptor), target]


def convert(runtime, content, lock):
    with ExitStack() as stack:
        directory = open_directory(stack, runtime)
        mounts, descriptors = [], []
        for name, (destination, mode) in FILES.items():
            pinned = lock["files"][name]
            binary = read_regular(directory, name, pinned["bytes"])
            if len(binary) != pinned["bytes"] or hashlib.sha256(binary).hexdigest() != pinned["sha256"]:
                raise ValueError("runtime file does not match its reviewed digest")
            descriptor, arguments = sealed_mount(stack, binary, destination, mode)
            mounts.extend(arguments)
            descriptors.append(descriptor)
        gconv = b"module CP1256// INTERNAL CP1256 1\n"
        descriptor, arguments = sealed_mount(stack, gconv, "/runtime/gconv/gconv-modules", "0444")
        descriptors.append(descriptor)
        result = subprocess.run(
            ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
             "--setenv", "LC_ALL", "C", "--setenv", "GCONV_PATH", "/runtime/gconv", "--chdir", "/",
             *mounts, *arguments, "/runtime/loader", "--library-path", "/runtime", "/runtime/iconv",
             "-f", "CP1256", "-t", "UTF-8"],
            input=content, capture_output=True, pass_fds=descriptors, check=False, timeout=10,
        )
    if result.returncode != 0 or len(result.stdout) > MAX_TEXT_BYTES * 4:
        raise ValueError("isolated conversion was unavailable")
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--expected-utf8-sha256", required=True)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{64}", args.expected_utf8_sha256):
        parser.error("expected a lowercase SHA-256 digest")
    try:
        lock = json.loads(RUNTIME_LOCK.read_text(encoding="utf-8"))
        legacy = read_snapshot(args.workspace, args.file)
        utf8 = convert(args.runtime, legacy, lock)
        text = utf8.decode("utf-8")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print(json.dumps({"status": "refused", "reason": "input scope, pinned runtime or isolated conversion"}))
        return 2
    digest = hashlib.sha256(utf8).hexdigest()
    disallowed_control = any(ord(character) < 32 and character not in "\t\r\n" for character in text)
    if disallowed_control or "\x7f" in text:
        print(json.dumps({"status": "invalid-text", "version": lock["version"]}))
        return 1
    same = digest == args.expected_utf8_sha256
    print(json.dumps({"status": "passed" if same else "mismatch", "version": lock["version"],
                      "source_bytes": len(legacy), "utf8_bytes": len(utf8), "utf8_sha256": digest}, sort_keys=True))
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
