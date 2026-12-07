---
name: polars-join-cardinality-review
description: Check the one-to-many cardinality of two synthetic key columns with a fixed in-memory Polars join.
license: MIT
---

1. Confirm the authorized fixture contains only synthetic integer keys. Use one JSON file with left and right key arrays, each with one to 64 positive integers. Left keys must be unique for the one-to-many contract.
2. Verify the exact Polars and runtime-32 wheel pins. In a read-only, no-network sandbox with a ten-second limit, run the reviewed Python with -I -B on tools/polars-join-cardinality/check.py WORKSPACE FIXTURE_JSON.
3. Report the native join cardinality result and joined row count. Exit 0 satisfies the cardinality check, exit 1 finds a left-key duplication, and exit 2 means invalid input or unavailable execution.
4. Count only the fixed inner join. A pass establishes left-key uniqueness in this fixture. Review referential coverage separately if the task requires matching every row.
