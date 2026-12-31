"""Review explicit join predicates in one authorized PostgreSQL SELECT file."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys


VERSION = "30.38.0"
WHEEL_SHA256 = "14821a4d618c2882fee96dd10cf96ec04b6a6acc34eba01ed83292a06b47feb1"
MAX_BYTES = 64 * 1024


def inspect(wheel, workspace, entry):
    with wheel.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != WHEEL_SHA256:
            raise ValueError("wheel does not match the reviewed SQLGlot package")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix != ".sql":
        raise ValueError("entry must be SQL inside the authorized workspace")
    with source.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("SQL source must contain 1–65,536 bytes")
    text = raw.decode("utf-8")
    worker = Path(__file__).resolve().with_name("inspect_joins.py")
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
        "--ro-bind", sys.base_prefix, sys.base_prefix,
        "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
        "--ro-bind", str(worker), "/tool/inspect_joins.py",
        "--ro-bind", str(wheel), "/tool/sqlglot.whl",
        "--setenv", "PYTHONPATH", "/tool/sqlglot.whl",
        sys.executable, "-B", "-P", "-S", "/tool/inspect_joins.py",
    ]
    run = subprocess.run(command, cwd="/", input=text, capture_output=True, text=True, timeout=15, check=False)
    if run.returncode not in (0, 2):
        raise ValueError(f"the isolated SQLGlot parser failed (exit {run.returncode})")
    result = json.loads(run.stdout)
    if run.returncode == 2:
        raise ValueError(result["reason"])
    if result["version"] != VERSION:
        raise ValueError("unexpected SQLGlot version")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.wheel.resolve(strict=True), args.workspace.resolve(strict=True), args.entry)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = not result["without_on_or_using"]
    print(json.dumps({"status": "passed" if passed else "join-findings", **result}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
