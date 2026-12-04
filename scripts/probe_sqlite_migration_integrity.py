"""Prove a SQLite fixture migration accepts a valid change and rolls back an invalid one."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/sqlite-migration-integrity/check.py"
BASELINE = """
CREATE TABLE customer (id INTEGER PRIMARY KEY);
CREATE TABLE invoice (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customer(id) DEFERRABLE INITIALLY DEFERRED
);
INSERT INTO customer (id) VALUES (1), (2);
INSERT INTO invoice (id, customer_id) VALUES (20, 1), (21, 2);
"""
SCHEMA_CHANGE = "ALTER TABLE invoice ADD COLUMN note TEXT NOT NULL DEFAULT 'legacy';\n"


def check(workspace, migration):
    (workspace / "change.sql").write_text(migration, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "baseline.sql", "change.sql",
         "--preserve", "invoice.id,customer_id"],
        cwd=workspace, capture_output=True, text=True, timeout=10, check=False,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(f"Unexpected migration result: {result.stdout}{result.stderr}")
    return {"exit": result.returncode, **json.loads(result.stdout)}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-sqlite-migration-") as folder:
        workspace = Path(folder)
        (workspace / "baseline.sql").write_text(BASELINE, encoding="utf-8")
        compatible = check(workspace, SCHEMA_CHANGE)
        if compatible["exit"] != 0 or compatible["database_changed"] is not True or compatible["preserved_row_counts"] != [2]:
            raise SystemExit(f"Valid migration did not preserve the two legacy references: {compatible}")
        orphan = check(workspace, SCHEMA_CHANGE + "UPDATE invoice SET customer_id=99 WHERE id=21;\n")
        if orphan["exit"] != 1 or orphan["rolled_back"] is not True or orphan["reason"] != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise SystemExit(f"Deferred violation did not restore the original database: {orphan}")
        relink = check(workspace, "UPDATE invoice SET customer_id=2 WHERE id=20;\n")
        if relink["exit"] != 1 or relink["rolled_back"] is not True or "preserved key" not in relink["reason"]:
            raise SystemExit(f"Key reassignment bypassed the preservation contract: {relink}")
        escape = check(workspace, "ATTACH DATABASE 'unexpected.db' AS extra;\n")
        if escape["exit"] != 1 or escape["reason"] != "SQLITE_AUTH" or (workspace / "unexpected.db").exists():
            raise SystemExit(f"External database access was not refused: {escape}")
        print(json.dumps({"status": "passed", "valid_migration": compatible, "deferred_fk_failure": orphan,
                          "changed_relationship_failure": relink, "attachment_refused": escape}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
