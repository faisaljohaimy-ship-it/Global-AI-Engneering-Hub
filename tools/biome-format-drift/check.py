"""Compare a bounded CSS or JavaScript file with the pinned Biome formatter."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


VERSION = "2.6.10"
BINARY_SHA256 = "9a81ccc455f1705939cd3220f8b5bc77cd726e2ab81cb7e9e60ecf1b1421bfc6"
MAX_BYTES = 256 * 1024
LANGUAGES = {".css", ".js", ".jsx", ".ts", ".tsx"}


def read_source(workspace, name):
    if name.is_absolute():
        raise ValueError("the source path must be relative to the workspace")
    source = (workspace / name).resolve(strict=True)
    if not source.is_relative_to(workspace) or source.suffix not in LANGUAGES:
        raise ValueError("expected an authorized CSS, JavaScript or TypeScript source file")
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("the source must be a regular file")
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("the source exceeds 256 KiB")
    data.decode("utf-8")
    return data, source.suffix


def check(binary, data, suffix):
    with binary.open("rb") as artifact:
        if hashlib.file_digest(artifact, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("the binary does not match reviewed Biome 2.6.10")
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", str(binary), "/biome", "--chdir", "/tmp", "--setenv", "HOME", "/tmp",
        "/biome", "format", "--stdin-file-path=source" + suffix,
        "--use-editorconfig=false", "--indent-style=space", "--indent-width=2", "--line-ending=lf",
    ]
    result = subprocess.run(command, input=data, capture_output=True, timeout=15, check=False)
    if result.returncode:
        raise ValueError(f"isolated formatting failed (exit {result.returncode})")
    return result.stdout == data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()
    try:
        data, suffix = read_source(args.workspace.resolve(strict=True), args.source)
        matches = check(args.binary.resolve(strict=True), data, suffix)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps({"status": "passed" if matches else "format-drift",
                      "version": VERSION, "extension": suffix, "input_bytes": len(data)}))
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main())
