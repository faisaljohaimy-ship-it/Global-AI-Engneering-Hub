"""Check ordered column names and logical types in one authorized Parquet file."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys


VERSION = "2.0.1"
NATIVE_SHA256 = "df8f5e3fc55cc374b87156d8780062385ee832c4122a457860d29e2a927b232f"
MAX_PARQUET_BYTES = 32 * 1024 * 1024
MAX_CONTRACT_BYTES = 32 * 1024
MAX_COLUMNS = 256


def authorized_file(workspace, entry, suffix):
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix != suffix:
        raise ValueError(f"entry must be a {suffix} file inside the authorized workspace")
    return source


def unique_mapping(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("schema contract repeats a JSON object key")
    return mapping


def contract(path):
    with path.open("rb") as handle:
        data = handle.read(MAX_CONTRACT_BYTES + 1)
    if len(data) > MAX_CONTRACT_BYTES:
        raise ValueError("schema contract exceeds 32 KiB")
    rows = json.loads(data, object_pairs_hook=unique_mapping)
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_COLUMNS:
        raise ValueError("contract must contain 1–256 ordered columns")
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"column", "type"} or not all(
            isinstance(value, str) and 1 <= len(value) <= 256 for value in row.values()
        ):
            raise ValueError("each schema column must contain a column name and logical type")
    if len({row["column"] for row in rows}) != len(rows):
        raise ValueError("schema contract repeats a column")
    return rows


def inspect(native, source):
    with native.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != NATIVE_SHA256:
            raise ValueError("DuckDB module does not match the reviewed Linux x86_64 wheel")
    if not 12 <= source.stat().st_size <= MAX_PARQUET_BYTES:
        raise ValueError("Parquet file exceeds the permitted size or is incomplete")
    with source.open("rb") as handle:
        header = handle.read(4)
        handle.seek(-4, 2)
        if header != b"PAR1" or handle.read(4) != b"PAR1":
            raise ValueError("expected a Parquet file with an ordinary unencrypted footer")
    worker = Path(__file__).resolve().with_name("inspect_parquet.py")
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/lib", "/lib", "--ro-bind", "/lib64", "/lib64",
        "--ro-bind", sys.base_prefix, sys.base_prefix,
        "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp",
        "--ro-bind", str(source), "/input/candidate.parquet",
        "--ro-bind", str(worker), "/tool/inspect_parquet.py",
        "--ro-bind", str(native), "/tool/native/_duckdb.abi3.so",
        "--setenv", "PYTHONPATH", "/tool/native",
        sys.executable, "-B", "-P", "-S", "/tool/inspect_parquet.py",
    ]
    run = subprocess.run(command, cwd="/", stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=20, check=False)
    if run.returncode:
        raise ValueError(f"the isolated DuckDB schema reader failed (exit {run.returncode})")
    observed = json.loads(run.stdout)
    if observed["version"] != VERSION or not 1 <= len(observed["columns"]) <= MAX_COLUMNS:
        raise ValueError("DuckDB returned an unsupported version or column count")
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", required=True, type=Path, help="reviewed DuckDB _duckdb.abi3.so")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path, help="Parquet file relative to workspace")
    parser.add_argument("--contract", required=True, type=Path, help="ordered JSON schema relative to workspace")
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        expected = contract(authorized_file(workspace, args.contract, ".json"))
        observed = inspect(args.native.resolve(strict=True), authorized_file(workspace, args.entry, ".parquet"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = observed["columns"] == expected
    print(json.dumps({"status": "passed" if passed else "schema-findings", **observed, "expected": expected}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
