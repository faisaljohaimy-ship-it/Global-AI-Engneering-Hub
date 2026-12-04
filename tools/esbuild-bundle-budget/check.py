"""Measure one offline browser JavaScript bundle with a reviewed esbuild binary."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


VERSION = "0.28.2"
LINUX_X64_BINARY_SHA256 = "e1698a3d5c6c0798fee4fd3b5cc816651f460c63d390a7a26ea4beb0b1884100"
MAX_BUNDLE_BYTES = 50 * 1024 * 1024
SUPPORTED_INPUTS = {".js", ".mjs", ".jsx", ".ts", ".tsx"}


def measure(binary, workspace, entry):
    with binary.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != LINUX_X64_BINARY_SHA256:
            raise ValueError("esbuild binary does not match the reviewed Linux x86_64 build")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix not in SUPPORTED_INPUTS:
        raise ValueError("entry must be a JavaScript or TypeScript file inside the authorized workspace")

    sandbox = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", str(workspace), "/src",
        "--ro-bind", str(binary), "/tool/esbuild", "--chdir", "/src",
        "/tool/esbuild", "./" + source.relative_to(workspace).as_posix(),
        "--bundle", "--minify", "--platform=browser", "--format=esm",
        "--target=es2022", "--log-level=error",
    ]
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(sandbox, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.DEVNULL, timeout=25, check=False)
        if result.returncode:
            raise ValueError(f"the sandboxed esbuild command failed (exit {result.returncode})")
        return output.tell()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True, help="reviewed Linux x86_64 esbuild")
    parser.add_argument("--workspace", type=Path, required=True, help="authorized source directory")
    parser.add_argument("--entry", type=Path, required=True, help="entry file relative to workspace")
    parser.add_argument("--max-bytes", type=int, required=True, help="maximum uncompressed bundle size")
    args = parser.parse_args()
    if not 1 <= args.max_bytes <= MAX_BUNDLE_BYTES:
        parser.error(f"--max-bytes must be between 1 and {MAX_BUNDLE_BYTES}")
    try:
        measured = measure(args.binary.resolve(strict=True), args.workspace.resolve(strict=True), args.entry)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = measured <= args.max_bytes
    print(json.dumps({
        "status": "passed" if passed else "over-budget",
        "version": VERSION,
        "bundle_bytes": measured,
        "max_bytes": args.max_bytes,
    }))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
