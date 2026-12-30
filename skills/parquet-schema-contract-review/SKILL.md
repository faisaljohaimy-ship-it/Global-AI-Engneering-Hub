---
name: parquet-schema-contract-review
description: Check selected Parquet files against an explicit ordered column-name and logical-type contract with a read-only DuckDB metadata query.
---

1. Confirm the authorized Parquet file and its expected ordered schema. The contract is a JSON array of objects with `column` and `type` strings, such as `[{"column":"record_id","type":"INTEGER"}]`.
2. Use the [reviewed DuckDB module](../../tools/duckdb-parquet-schema/README.md). Run `python3 tools/duckdb-parquet-schema/check.py --native <reviewed-module> --workspace <authorized-dir> --entry <relative-parquet> --contract <relative-json>`.
3. Report observed and expected columns. Exit 0 means they match, exit 1 reports drift, and exit 2 reports an invalid or unavailable check.
4. Keep the assessment to column names, order and DuckDB's logical types. This local check does not evaluate row contents, value distributions, nullability or encrypted datasets.
