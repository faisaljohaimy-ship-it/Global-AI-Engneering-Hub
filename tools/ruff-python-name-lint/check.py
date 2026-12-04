"""Review unused imports and undefined names in one authorized Python file."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import subprocess


VERSION = "0.17.6"
LINUX_X64_BINARY_SHA256 = "8fb6a01bcc4c3e610aeb445642d4dbd928889bb0aee66aad50bbf9606414757d"
MAX_SOURCE_BYTES = 256 * 1024


def lint(binary, workspace, entry):
    with binary.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != LINUX_X64_BINARY_SHA256:
            raise ValueError("Ruff executable does not match the reviewed Linux x86_64 build")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix not in {".py", ".pyi"}:
        raise ValueError("entry must be a Python file inside the authorized workspace")
    with source.open("rb") as handle:
        contents = handle.read(MAX_SOURCE_BYTES + 1)
    if len(contents) > MAX_SOURCE_BYTES:
        raise ValueError("Python source exceeds the 256 KiB limit")
    contents.decode("utf-8")

    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--tmpfs", "/tmp",
        "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
        "--ro-bind", str(binary), "/tool/ruff",
        "/tool/ruff", "check", "--isolated", "--no-cache", "--no-fix", "--ignore-noqa",
        "--select", "F401,F821", "--output-format", "json", f"--stdin-filename={source.name}", "-",
    ]
    result = subprocess.run(command, cwd="/", input=contents, capture_output=True, timeout=15, check=False)
    if result.returncode not in {0, 1}:
        raise ValueError(f"the isolated Ruff check failed (exit {result.returncode})")
    messages = [
        {"code": item["code"], "message": item["message"], **item["location"]}
        for item in json.loads(result.stdout)
    ]
    return result.returncode, messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path, help="reviewed Linux x86_64 Ruff")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path, help="Python file relative to the authorized workspace")
    args = parser.parse_args()
    try:
        code, messages = lint(args.binary.resolve(strict=True), args.workspace.resolve(strict=True), args.entry)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    print(json.dumps({
        "status": "findings" if code else "passed",
        "version": VERSION, "findings": len(messages), "diagnostics": messages[:100],
    }))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
