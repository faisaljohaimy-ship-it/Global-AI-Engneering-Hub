"""Exercise exact schema, column-type drift and file-scope denial for Parquet."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import _duckdb


MATCHING = "COPY (SELECT 7::INTEGER AS record_id, 12.34::DECIMAL(8,2) AS amount, [1, 2] AS samples) TO ? (FORMAT PARQUET)"
TYPE_DRIFT = "COPY (SELECT 7::BIGINT AS record_id, 12.34::DECIMAL(8,2) AS amount, [1, 2] AS samples) TO ? (FORMAT PARQUET)"
CONTRACT = [
    {"column": "record_id", "type": "INTEGER"},
    {"column": "amount", "type": "DECIMAL(8,2)"},
    {"column": "samples", "type": "INTEGER[]"},
]


def run_case(native, tool, workspace, entry, expected_exit, expected_type=None):
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--native", str(native), "--workspace", str(workspace),
         "--entry", entry, "--contract", "contract.json"],
        capture_output=True, text=True, timeout=25, check=False,
    )
    observed = json.loads(run.stdout)
    if run.returncode != expected_exit:
        raise RuntimeError(f"{entry} exited {run.returncode}: {run.stdout} {run.stderr}")
    if expected_exit in {0, 1} and (not observed.get("scope_locked") or observed["columns"][0]["type"] != expected_type):
        raise RuntimeError(f"unexpected schema in {entry}: {observed}")
    if expected_exit == 2 and "inside the authorized workspace" not in observed.get("reason", ""):
        raise RuntimeError(f"missing expected path refusal in {entry}: {observed}")
    return {"exit": run.returncode, **observed}


def checksum(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def probe(native, tool):
    if Path(_duckdb.__file__).resolve() != native or _duckdb.__version__ != "2.0.1":
        raise ValueError("fixture generator requires the same reviewed DuckDB module")
    with tempfile.TemporaryDirectory(prefix="f1-parquet-schema-") as folder:
        root = Path(folder)
        workspace = root / "authorized"
        workspace.mkdir()
        matching = workspace / "matching.parquet"
        drift = workspace / "drift.parquet"
        outside = root / "outside.parquet"
        with _duckdb.connect(":memory:", config={"autoload_known_extensions": "false",
                                                "autoinstall_known_extensions": "false"}) as connection:
            connection.execute(MATCHING, [str(matching)])
            connection.execute(TYPE_DRIFT, [str(drift)])
            connection.execute(MATCHING, [str(outside)])
        (workspace / "escape.parquet").symlink_to(outside)
        spec = workspace / "contract.json"
        spec.write_text(json.dumps(CONTRACT), encoding="utf-8")
        original = {path: checksum(path) for path in (matching, drift, outside, spec)}
        cases = {
            "matching": run_case(native, tool, workspace, matching.name, 0, "INTEGER"),
            "type-drift": run_case(native, tool, workspace, drift.name, 1, "BIGINT"),
            "symlink-excluded": run_case(native, tool, workspace, "escape.parquet", 2),
        }
        if any(checksum(path) != digest for path, digest in original.items()):
            raise RuntimeError("schema review changed a fixture")
    return {"status": "passed", "cases": cases, "inputs_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/duckdb-parquet-schema/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.native.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
