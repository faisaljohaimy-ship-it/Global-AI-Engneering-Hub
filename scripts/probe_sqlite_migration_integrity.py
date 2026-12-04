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
CREATE TABLE sample_token (value TEXT COLLATE BINARY);
INSERT INTO sample_token VALUES ('Z'), ('a'), ('a');
CREATE TABLE sample_storage (value BLOB);
INSERT INTO sample_storage VALUES (5);
/* Keep the fixture migration synthetic; the parent keys predate this change. */
"""
SCHEMA_CHANGE = "ALTER TABLE invoice ADD COLUMN note TEXT NOT NULL DEFAULT 'legacy; /* value */ -- value';\n"


def check(workspace, migration, preserve="invoice.id,customer_id"):
    (workspace / "change.sql").write_text(migration, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "baseline.sql", "change.sql",
         "--preserve", preserve],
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
        compatible = check(workspace, SCHEMA_CHANGE.rstrip() + " -- trailing comment; continued")
        if compatible["exit"] != 0 or compatible["database_changed"] is not True or compatible["preserved_row_counts"] != [2]:
            raise SystemExit(f"Valid migration did not preserve the two legacy references: {compatible}")
        block_comment = check(workspace, SCHEMA_CHANGE + "/* trailing block; comment */\n")
        if block_comment["exit"] != 0 or not block_comment["database_changed"]:
            raise SystemExit(f"A trailing SQLite block comment was rejected: {block_comment}")
        incomplete = check(workspace, SCHEMA_CHANGE + "/* begin */ UPDATE invoice SET customer_id=2 /* end */")
        if incomplete["exit"] != 1 or not incomplete["rolled_back"] or "terminated" not in incomplete["reason"]:
            raise SystemExit(f"An unterminated SQL statement was not rejected: {incomplete}")
        quoted = check(workspace, SCHEMA_CHANGE + "UPDATE invoice SET note='unfinished; -- still a value")
        if quoted["exit"] != 1 or not quoted["rolled_back"] or "terminated" not in quoted["reason"]:
            raise SystemExit(f"An unterminated quote was not rejected: {quoted}")
        unfinished_comment = check(workspace, SCHEMA_CHANGE + "/* unfinished; comment")
        if unfinished_comment["exit"] != 1 or not unfinished_comment["rolled_back"]:
            raise SystemExit(f"An unterminated block comment was not rejected: {unfinished_comment}")
        orphan = check(workspace, SCHEMA_CHANGE + "UPDATE invoice SET customer_id=99 WHERE id=21;\n")
        if orphan["exit"] != 1 or orphan["rolled_back"] is not True or orphan["reason"] != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise SystemExit(f"Deferred violation did not restore the original database: {orphan}")
        relink = check(workspace, "UPDATE invoice SET customer_id=2 WHERE id=20;\n")
        if relink["exit"] != 1 or relink["rolled_back"] is not True or "preserved key" not in relink["reason"]:
            raise SystemExit(f"Key reassignment bypassed the preservation contract: {relink}")
        escape = check(workspace, "ATTACH DATABASE 'unexpected.db' AS extra;\n")
        if escape["exit"] != 1 or escape["reason"] != "SQLITE_AUTH" or (workspace / "unexpected.db").exists():
            raise SystemExit(f"External database access was not refused: {escape}")
        collation = check(
            workspace,
            "DROP TABLE sample_token; CREATE TABLE sample_token (value TEXT COLLATE NOCASE); "
            "INSERT INTO sample_token VALUES ('a'), ('a'), ('Z');",
            "sample_token.value",
        )
        if collation["exit"] != 0 or collation["preserved_row_counts"] != [3]:
            raise SystemExit(f"Row order or collation changed tuple preservation: {collation}")
        storage = check(workspace, "UPDATE sample_storage SET value = 5.0;", "sample_storage.value")
        if storage["exit"] != 1 or not storage["rolled_back"] or "preserved key" not in storage["reason"]:
            raise SystemExit(f"A changed SQLite storage class went undetected: {storage}")
        print(json.dumps({"status": "passed", "valid_migration": compatible, "deferred_fk_failure": orphan,
                          "changed_relationship_failure": relink, "attachment_refused": escape,
                          "trailing_block_comment": block_comment, "incomplete_statement_refused": incomplete,
                          "unterminated_quote_refused": quoted, "unterminated_comment_refused": unfinished_comment,
                          "collation_order_preserved": collation, "storage_class_change_refused": storage}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
