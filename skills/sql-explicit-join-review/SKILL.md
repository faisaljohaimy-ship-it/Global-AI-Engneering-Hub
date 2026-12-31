---
name: sql-explicit-join-review
description: Audit the parsed join syntax of one PostgreSQL SELECT for explicit ON or USING predicates, including joins inside CTEs.
---

1. Identify one authorized PostgreSQL SELECT file. Use the [reviewed SQLGlot wheel](../../tools/sqlglot-join-review/README.md).
2. Run `python3 tools/sqlglot-join-review/check.py --wheel <reviewed-wheel> --workspace <authorized-dir> --entry <relative-sql>`.
3. Report the number of joins and which ones lack ON or USING in the parsed query. Review intentional NATURAL and CROSS joins separately. An explicit predicate establishes syntax and leaves selectivity, correctness and query-plan behavior to a separate check.
4. Keep the check static. Exit 0 means no missing predicates were found. Exit 1 reports a finding. Exit 2 indicates invalid or unavailable input.
