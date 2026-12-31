"""Audit pinned Go and toolchain directives in one authorized go.mod file."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


VERSION = "go1.27.4"
BINARY_BYTES = 17_256_487
BINARY_SHA256 = "de0ae3e082ce7599eae4fb69fa2ef1e43b8f31ffd3fce62cdf81930aa9005050"
MAX_GO_MOD_BYTES = 64 * 1024


def bounded(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit:
            raise ValueError("expected a bounded regular file")
        contents = handle.read(limit + 1)
    if len(contents) > limit:
        raise ValueError("input exceeds its byte limit")
    return contents


def snapshot(handle, contents):
    handle.write(contents)
    handle.seek(0)
    return handle.fileno()


def scan(binary, source):
    executable = bounded(binary, BINARY_BYTES)
    if len(executable) != BINARY_BYTES or sha256(executable).hexdigest() != BINARY_SHA256:
        raise ValueError("Go executable does not match the reviewed Linux x86_64 release")
    contents = bounded(source, MAX_GO_MOD_BYTES)
    contents.decode("utf-8")
    with tempfile.TemporaryFile() as program, tempfile.TemporaryFile() as modfile:
        binary_fd = snapshot(program, executable)
        mod_fd = snapshot(modfile, contents)
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
            "--setenv", "GOROOT", "/tool/go-root", "--setenv", "GOENV", "off",
            "--setenv", "GOTOOLCHAIN", "local", "--setenv", "GOPROXY", "off",
            "--setenv", "GOSUMDB", "off", "--setenv", "GOWORK", "off",
            "--setenv", "GOVCS", "*:off", "--perms", "0555", "--ro-bind-data", str(binary_fd), "/tool/go-root/bin/go",
            "--ro-bind-data", str(mod_fd), "/input/go.mod", "--chdir", "/input",
            "/tool/go-root/bin/go", "mod", "edit", "-json", "go.mod",
        ]
        run = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=12, check=False, pass_fds=(binary_fd, mod_fd))
    if run.returncode:
        raise ValueError(f"the isolated Go module parser failed (exit {run.returncode})")
    data = json.loads(run.stdout)
    return {
        "go": data.get("Go"),
        "toolchain": data.get("Toolchain"),
        "local_replacements": sum(not replacement["New"].get("Version") for replacement in data.get("Replace", [])),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    parser.add_argument("--target", required=True, help="exact expected Go version, for example 1.27.4")
    args = parser.parse_args()
    try:
        if args.entry.is_absolute() or not re.fullmatch(r"1\.[0-9]{1,3}\.[0-9]{1,3}", args.target):
            raise ValueError("use an authorized relative module path and exact Go patch version")
        workspace = args.workspace.resolve(strict=True)
        source = (workspace / args.entry).resolve(strict=True)
        if not source.is_relative_to(workspace) or source.name != "go.mod":
            raise ValueError("entry must be a go.mod file inside the authorized workspace")
        result = scan(args.binary, source)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    expected_toolchain = "go" + args.target
    passed = (result["go"], result["toolchain"], result["local_replacements"]) == (args.target, expected_toolchain, 0)
    print(json.dumps({"status": "passed" if passed else "directive-findings", "version": VERSION,
                      "expected_go": args.target, "expected_toolchain": expected_toolchain, **result}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
