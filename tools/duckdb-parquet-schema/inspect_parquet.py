"""Read the schema of the one Parquet file mounted for this worker."""

import json

import _duckdb


MOUNTED_PARQUET = "/input/candidate.parquet"


def describe():
    config = {
        "autoload_known_extensions": "false",
        "autoinstall_known_extensions": "false",
        "allow_unsigned_extensions": "false",
        "allow_community_extensions": "false",
        "threads": "1",
        "memory_limit": "128MB",
        "max_temp_directory_size": "0B",
    }
    with _duckdb.connect(":memory:", config=config) as connection:
        connection.execute("SET allowed_paths = ?", [[MOUNTED_PARQUET]])
        connection.execute("SET enable_external_access = false")
        connection.execute("SET lock_configuration = true")
        settings = connection.execute(
            "SELECT current_setting('enable_external_access'), "
            "current_setting('autoload_known_extensions'), current_setting('autoinstall_known_extensions'), "
            "current_setting('allowed_paths'), current_setting('lock_configuration')"
        ).fetchone()
        if settings != (False, False, False, [MOUNTED_PARQUET], True):
            raise RuntimeError("DuckDB scope settings are unavailable")
        columns = connection.execute("DESCRIBE SELECT * FROM read_parquet(?)", [MOUNTED_PARQUET]).fetchall()
    return {"version": _duckdb.__version__, "scope_locked": True,
            "columns": [{"column": row[0], "type": row[1]} for row in columns]}


if __name__ == "__main__":
    print(json.dumps(describe()))
