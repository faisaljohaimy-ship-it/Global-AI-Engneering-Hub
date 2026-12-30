---
name: postgres-deferred-constraint-review
description: Review PostgreSQL deferrable foreign-key behavior using a bounded synthetic transaction in local PGlite.
license: MIT
---

1. Confirm the task concerns the synthetic initially deferred foreign key. Use an authorized local JSON array of the expected outcome (commit or rollback), new parent IDs, and child/parent ID pairs. Supply positive integers and no SQL.
2. Verify the private PGlite runtime against the pinned package and run in a read-only, no-network sandbox with a ten-second limit. Run node tools/pglite-deferred-constraint/check.cjs RUNTIME_DIR WORKSPACE FIXTURE_JSON.
3. Report the commit or rollback, SQLSTATE, and final row counts. Exit 0 matches the expectation, exit 1 finds a mismatch, and exit 2 reports unusable inputs or runtime. Include a child written before a matching parent and a second fixture that leaves the child unresolved.
4. This tests only the fixed schema in an in-memory PostgreSQL runtime. It does not contact an external database or establish database migration safety.
