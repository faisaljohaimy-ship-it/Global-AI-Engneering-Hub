---
name: postgres-index-review
description: Audit PostgreSQL index coverage for a specific filter or join using schema and query plans. Use for an explicit PostgreSQL index review in an authorized checkout.
license: MIT
---

1. Read only the query, affected migration, and known indexes in the authorized checkout. Start with the [upstream predicate and join example](references/query-missing-indexes.md).
2. Identify the table, predicate or join, data distribution, and existing indexes. Check for coverage by an existing composite index before proposing another one.
3. Compare EXPLAIN JSON plans on a disposable database using synthetic data. Check that results remain equivalent. PostgreSQL may correctly choose a sequential scan for a small table or a low-selectivity predicate.
4. Report the observed plan change, write and storage tradeoffs, and what requires representative traffic and data. The upstream numerical speedup is illustrative.
5. Leave production queries, DDL, and deployments to the authorized review and release process.
