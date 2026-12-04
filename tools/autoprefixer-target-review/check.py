"""Require a specific property in CSS transformed for one explicit browser target."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess


MAX_INPUT = 256 * 1024
LOCK_SHA256 = "b754c5cd7cfc1ed7cbdb617697e9aaa917276446cd012a315453304481c6311f"
TARGET = re.compile(r"(?:chrome|edge|firefox|ios_saf|safari) [1-9]\d{0,2}(?:\.\d{1,2})?")
PROPERTY = re.compile(r"-?[a-z][a-z0-9-]{0,63}")


def read_source(workspace, relative):
    source = (workspace / relative).resolve(strict=True)
    if relative.is_absolute() or not source.is_relative_to(workspace) or source.suffix != ".css":
        raise ValueError("expected a relative CSS file in the authorized workspace")
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("the stylesheet must be a regular file")
        data = handle.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT:
        raise ValueError("the stylesheet exceeds 256 KiB")
    data.decode("utf-8")
    return data


def run(install, target, property_name, data):
    if not TARGET.fullmatch(target) or not PROPERTY.fullmatch(property_name):
        raise ValueError("expected one supported browser with an explicit version and a CSS property name")
    lock = (install / "package-lock.json").read_bytes()
    if hashlib.sha256(lock).hexdigest() != LOCK_SHA256:
        raise ValueError("the package lock does not match the reviewed Autoprefixer installation")
    node = shutil.which("node")
    if not node:
        raise ValueError("a reviewed Node.js runtime is required")
    worker = Path(__file__).resolve().with_name("worker.cjs")
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", str(Path(node).resolve(strict=True)), "/node",
        "--ro-bind", str(worker), "/worker.cjs", "--ro-bind", str(install), "/runtime",
        "--chdir", "/tmp", "--setenv", "HOME", "/tmp",
        "/node", "/worker.cjs", target, property_name,
    ]
    result = subprocess.run(command, input=data, capture_output=True, timeout=15, check=False)
    if result.returncode not in (0, 1, 2):
        raise ValueError("isolated Autoprefixer failed to run")
    report = json.loads(result.stdout)
    if not isinstance(report, dict):
        raise ValueError("Autoprefixer did not return a diagnostic object")
    return result.returncode, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-root", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target", required=True)
    parser.add_argument("--require-property", required=True)
    args = parser.parse_args()
    try:
        data = read_source(args.workspace.resolve(strict=True), args.source)
        code, report = run(args.tool_root.resolve(strict=True), args.target, args.require_property, data)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        code, report = 2, {"status": "unavailable", "reason": str(error)}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
