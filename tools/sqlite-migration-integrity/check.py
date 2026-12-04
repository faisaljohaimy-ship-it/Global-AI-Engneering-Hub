"""Rehearse a reviewed migration against a synthetic in-memory SQLite fixture."""

import argparse
from collections import Counter
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat


MAX_SQL_BYTES = 64 * 1024
MAX_ROWS = 10_000
PRESERVE = re.compile(r"[A-Za-z_]\w*\.[A-Za-z_]\w*(?:,[A-Za-z_]\w*)*", re.ASCII)
ACTIONS = {
    sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT,
    sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_CREATE_TABLE,
    sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_CREATE_INDEX,
    sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_REINDEX, sqlite3.SQLITE_RECURSIVE,
}
FUNCTIONS = {"abs", "coalesce", "ifnull", "length", "lower", "printf", "substr", "trim", "upper",
             "sqlite_rename_column", "sqlite_rename_quotefix", "sqlite_rename_table", "sqlite_rename_test"}


def authorize(action, _name, function, database, _trigger):
    if action == sqlite3.SQLITE_FUNCTION and function in FUNCTIONS:
        return sqlite3.SQLITE_OK
    if action in ACTIONS and database in {None, "main"}:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def read_sql(workspace, path):
    path = workspace / path
    if path.suffix != ".sql" or not path.parent.resolve(strict=True).is_relative_to(workspace):
        raise ValueError("Expected a .sql file inside the approved fixture workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SQL_BYTES:
            raise ValueError("Expected a regular SQL fixture under 64 KiB.")
        data = file.read(MAX_SQL_BYTES + 1)
    if len(data) > MAX_SQL_BYTES:
        raise ValueError("The SQL fixture exceeded 64 KiB while it was being read.")
    return data.decode("utf-8")


def run_sql(connection, sql):
    # Avoid executescript: it can commit an existing transaction before running SQL.
    if sql.count(";") > 256:
        raise ValueError("Expected a fixture with at most 256 semicolons.")
    connection.set_authorizer(authorize)
    try:
        pending = ""
        applied = 0
        *parts, tail = sql.split(";")
        for part in parts:
            pending += part + ";"
            if sqlite3.complete_statement(pending):
                connection.execute(pending)
                applied += 1
                pending = ""
        # Every complete statement has run. A leading empty statement lets the
        # SQLite parser accept trailing whitespace and comments without running them.
        if not applied or not sqlite3.complete_statement(";" + pending + tail):
            raise ValueError("Expected SQLite statements terminated by semicolons.")
    finally:
        connection.set_authorizer(None)


def check_rows(connection, rules):
    preserved = []
    for rule in rules:
        table, names = rule.split(".")
        fields = ", ".join(f'"{name}"' for name in names.split(","))
        columns = {column[1] for column in connection.execute(f'PRAGMA table_info("{table}")')}
        if not set(names.split(",")) <= columns:
            raise ValueError("A preservation rule references a missing table or column.")
        rows = connection.execute(f'SELECT {fields} FROM "{table}" LIMIT {MAX_ROWS + 1}').fetchall()
        if len(rows) > MAX_ROWS:
            raise ValueError("A preservation rule exceeds the synthetic row limit.")
        # SQLite collations can reorder rows, and Python equates int and float values.
        preserved.append(Counter(tuple((type(value), value) for value in row) for row in rows))
    return preserved


def rehearse(connection, baseline, migration, rules):
    connection.execute("PRAGMA foreign_keys = ON")
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ValueError("SQLite foreign key enforcement is unavailable.")
    connection.execute("PRAGMA max_page_count = 1024")
    connection.execute("PRAGMA temp_store = MEMORY")
    connection.execute("BEGIN")
    run_sql(connection, baseline)
    connection.commit()
    initial = connection.serialize()
    preserved = check_rows(connection, rules)

    connection.execute("BEGIN")
    try:
        run_sql(connection, migration)
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("The migrated SQLite fixture failed its integrity check.")
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if check_rows(connection, rules) != preserved and not violations:
            raise ValueError("The migration changed the requested preserved key tuples.")
        connection.commit()  # SQLite rejects deferred foreign-key violations at this boundary.
        if violations:
            raise ValueError("Committed fixture unexpectedly reports a foreign-key violation.")
    except (ValueError, sqlite3.Error) as error:
        connection.rollback()
        if connection.serialize() != initial:
            raise ValueError("The rejected migration did not restore the synthetic database.") from error
        return {"accepted": False, "rolled_back": True,
                "reason": getattr(error, "sqlite_errorname", str(error))}
    return {"accepted": True, "database_changed": connection.serialize() != initial,
            "foreign_key_violations": 0, "preserved_row_counts": [rows.total() for rows in preserved]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Authorized synthetic fixture directory")
    parser.add_argument("baseline", type=Path)
    parser.add_argument("migration", type=Path)
    parser.add_argument("--preserve", action="append", required=True, help="Exact row tuples as table.col[,col]")
    args = parser.parse_args()
    if len(args.preserve) > 12 or not all(PRESERVE.fullmatch(rule) for rule in args.preserve):
        parser.error("Use at most 12 preservation rules in table.col[,col] format.")
    try:
        workspace = args.workspace.resolve(strict=True)
        baseline = read_sql(workspace, args.baseline)
        migration = read_sql(workspace, args.migration)
        with contextlib.closing(sqlite3.connect(":memory:")) as connection:
            connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_SQL_BYTES)
            connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            connection.setlimit(sqlite3.SQLITE_LIMIT_VDBE_OP, 100_000)
            ticks = 0

            def stop_if_budget_exhausted():
                nonlocal ticks
                ticks += 1
                return ticks > 10_000

            connection.set_progress_handler(stop_if_budget_exhausted, 100)
            version = connection.execute("SELECT sqlite_source_id()").fetchone()[0]
            result = rehearse(connection, baseline, migration, args.preserve)
    except (OSError, ValueError, sqlite3.Error, MemoryError) as error:
        parser.error(str(error))
    print(json.dumps({"sqlite": sqlite3.sqlite_version, "sqlite_source_id": version, **result}, sort_keys=True))
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
