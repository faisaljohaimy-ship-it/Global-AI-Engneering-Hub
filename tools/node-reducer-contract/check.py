"""Run JSON-defined reducer transition checks with the Node.js built-in test runner."""

import argparse
from decimal import Decimal, DecimalException
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory


NODE_VERSION = "24.23.0"
NODE_SHA256 = "20cde0b1c49e2e26eb1807a4db216f18b015dd4c94e7a04fcab6b1bbaed35ec7"
MAX_INPUT = 64 * 1024
MAX_SAFE_INTEGER = (1 << 53) - 1
VECTOR_KEYS = {"state", "action", "expected"}


def bounded_file(workspace, relative, extension):
    path = (workspace / relative).resolve(strict=True)
    if relative.is_absolute() or not path.is_relative_to(workspace) or path.suffix != extension:
        raise ValueError(f"expected an authorized relative {extension} file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("input is not a regular file")
        content = handle.read(MAX_INPUT + 1)
    if len(content) > MAX_INPUT:
        raise ValueError("input exceeds 64 KiB")
    return content.decode("utf-8")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def safe_integer(token):
    value = int(token)
    if abs(value) > MAX_SAFE_INTEGER:
        raise ValueError("JSON integer exceeds the JavaScript safe range")
    return -0.0 if token == "-0" else value


def precise_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("JSON numbers must be finite")
    try:
        decimal = Decimal(token)
    except DecimalException as error:
        raise ValueError("JSON decimal does not round-trip through a JavaScript number") from error
    if decimal == decimal.to_integral_value() and decimal.copy_abs() > MAX_SAFE_INTEGER:
        raise ValueError("JSON integer exceeds the JavaScript safe range")
    if decimal != Decimal(str(value)):
        raise ValueError("JSON decimal does not round-trip through a JavaScript number")
    return value


def reject_constant(_token):
    raise ValueError("JSON numbers must be finite")


def run(binary, module, vectors):
    with binary.open("rb") as artifact:
        if hashlib.file_digest(artifact, "sha256").hexdigest() != NODE_SHA256:
            raise ValueError("binary does not match the reviewed Linux x64 Node.js runtime")
    driver = Path(__file__).resolve().with_name("contract.test.mjs")
    with TemporaryDirectory(prefix="f1-reducer-") as directory:
        suite = Path(directory)
        shutil.copyfile(driver, suite / "contract.test.mjs")
        (suite / "reducer.mjs").write_text(module, encoding="utf-8")
        (suite / "cases.json").write_text(json.dumps(vectors), encoding="utf-8")
        command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", str(binary), "/node", "--ro-bind", str(suite), "/suite",
            "--chdir", "/suite", "--setenv", "HOME", "/tmp",
            "/node", "--test", "--test-concurrency=1", "--test-reporter=tap", "/suite/contract.test.mjs",
        ]
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=False)
    footer = dict(re.findall(rb"^# (tests|pass|fail) (\d+)$", result.stdout, re.MULTILINE))
    if result.returncode not in (0, 1) or not all(key in footer for key in (b"tests", b"pass", b"fail")):
        raise ValueError("the isolated Node test did not return a TAP result")
    total, passed, failed = (int(footer[key]) for key in (b"tests", b"pass", b"fail"))
    if total != len(vectors) or passed + failed != total or (result.returncode == 0) != (failed == 0):
        raise ValueError("test totals or exit status do not match the requested cases")
    return result.returncode, {
        "status": "failed" if failed else "passed", "version": NODE_VERSION,
        "tests": total, "passed": passed, "failed": failed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--module", required=True, type=Path)
    parser.add_argument("--cases", required=True, type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        module = bounded_file(workspace, args.module, ".mjs")
        vectors = json.loads(
            bounded_file(workspace, args.cases, ".json"), object_pairs_hook=unique_object,
            parse_int=safe_integer, parse_float=precise_number, parse_constant=reject_constant,
        )
        if not isinstance(vectors, list) or not 1 <= len(vectors) <= 32:
            raise ValueError("expected between one and 32 reducer vectors")
        if any(not isinstance(vector, dict) or set(vector) != VECTOR_KEYS for vector in vectors):
            raise ValueError("each vector must contain state, action, and expected")
        code, report = run(args.binary.resolve(strict=True), module, vectors)
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as error:
        code, report = 2, {"status": "unavailable", "reason": str(error)}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
