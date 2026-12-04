"""Check REUSE attribution on an authorized source export using FSFE REUSE."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


VERSION = "6.2.0"
SOURCE_SHA256 = "4feae057a2334c9a513e6933cdb9be819d8b822f3b5b435a36138bd218897d23"
DEPS_SHA256 = "1cee2162ce2a28cfb1a56bf8eacae37525a419863fe00a5b38922e6b5b5b5fc5"


def check(runtime, workspace):
    for filename, expected in (("reuse-6.2.0.tar.gz", SOURCE_SHA256), ("dependencies.txt", DEPS_SHA256)):
        with (runtime / filename).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError(f"runtime input does not match the reviewed pin: {filename}")

    python = Path(sys.executable).resolve(strict=True)
    prefix = Path(sys.base_prefix).resolve(strict=True)
    sandbox = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
    ]
    if not prefix.is_relative_to(Path("/usr")):
        sandbox.extend(("--ro-bind", str(prefix), str(prefix)))
    sandbox.extend((
        "--ro-bind", str(runtime), "/tool",
        "--ro-bind", str(workspace), "/source",
        "--chdir", "/source", "--setenv", "PYTHONPATH", "/tool/src:/tool/site",
        "--setenv", "PATH", "/unavailable", "--setenv", "HOME", "/tmp",
        str(python), "-s", "-B", "-P", "-m", "reuse", "--no-multiprocessing",
        "--root", "/source", "lint", "--json",
    ))
    result = subprocess.run(sandbox, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False)
    if result.returncode not in (0, 1):
        raise ValueError(f"isolated REUSE check failed to run (exit {result.returncode})")
    report = json.loads(result.stdout)
    if not isinstance(report, dict) or report.get("reuse_tool_version") != VERSION:
        raise ValueError("the isolated result does not identify reviewed REUSE version 6.2.0")
    summary = report.get("summary")
    failures = report.get("non_compliant")
    if not isinstance(summary, dict) or not isinstance(failures, dict):
        raise ValueError("REUSE did not return an attribution report")
    compliant = result.returncode == 0
    if summary.get("compliant") is not compliant:
        raise ValueError("REUSE exit status and attribution report disagree")
    return result.returncode, {
        "status": "passed" if compliant else "failed",
        "version": VERSION,
        "spec": report.get("reuse_spec_version"),
        "files": summary.get("files_total"),
        "non_compliant": {key: paths for key, paths in failures.items() if paths},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-root", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    try:
        code, report = check(args.tool_root.resolve(strict=True), args.workspace.resolve(strict=True))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, report = 2, {"status": "unavailable", "reason": str(error)}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
