"""Run ShellCheck against one authorized Bash script without executing it."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


VERSION = "0.12.0"
LINUX_X64_BINARY_SHA256 = "2e1c33d3178d2638978618a20bdb9d0dc099899d2570d91a6f5cc37224aece46"
MAX_SCRIPT_BYTES = 256 * 1024


def lint(binary, workspace, entry):
    with binary.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != LINUX_X64_BINARY_SHA256:
            raise ValueError("ShellCheck binary does not match the reviewed Linux x86_64 build")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    script = (workspace / entry).resolve(strict=True)
    if not script.is_relative_to(workspace) or not script.is_file():
        raise ValueError("entry must be a file inside the authorized workspace")
    with script.open("rb") as handle:
        contents = handle.read(MAX_SCRIPT_BYTES + 1)
    if not 1 <= len(contents) <= MAX_SCRIPT_BYTES:
        raise ValueError("Bash script must contain between 1 and 262144 bytes")
    contents.decode("utf-8")

    sandbox = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", str(binary), "/tool/shellcheck",
        "/tool/shellcheck", "--norc", "--shell=bash", "--format=json1", "-",
    ]
    run = subprocess.run(sandbox, input=contents, capture_output=True, timeout=20, check=False)
    if run.returncode not in {0, 1}:
        raise ValueError(f"the sandboxed ShellCheck command failed (exit {run.returncode})")
    return run.returncode, json.loads(run.stdout)["comments"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True, help="reviewed Linux x86_64 ShellCheck")
    parser.add_argument("--workspace", type=Path, required=True, help="authorized source directory")
    parser.add_argument("--entry", type=Path, required=True, help="Bash script relative to workspace")
    args = parser.parse_args()
    try:
        code, comments = lint(args.binary.resolve(strict=True), args.workspace.resolve(strict=True), args.entry)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps({"status": "passed" if code == 0 else "findings", "version": VERSION, "comments": comments}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
