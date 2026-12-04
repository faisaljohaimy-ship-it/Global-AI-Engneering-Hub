---
name: sqlite-migration-integrity-review
description: Rehearse a reviewed SQLite migration against a synthetic legacy schema and check that references and selected key tuples survive. Use for a SQLite migration integrity or rollback audit.
license: MIT
---

1. Build an authorized synthetic fixture with an old schema, representative row relationships, and one proposed migration under the same directory. Provide both as UTF-8 SQL with semicolon-terminated statements. Identify the row tuples that must remain exactly equal across the migration. Use synthetic inputs.
2. Run with the reviewed SQLite engine embedded in Python. The evidence pins its SQLite source ID. Keep the checkout read-only, disable network access, and use a private temp directory. The tool opens a fresh in-memory database and restricts fixture SQL to supported schema and row changes.

   ```sh
   python3 -I -B tools/sqlite-migration-integrity/check.py \
     --workspace "$AUTHORIZED_SYNTHETIC_FIXTURES" baseline.sql migration.sql \
     --preserve invoice.id,customer_id
   ```

3. Report the engine version, committed or rolled-back result, and the preserved tuple count. Exit 0 means the fixture passed, 1 means the migration was rejected and the fixture restored, and 2 means invalid inputs or a baseline/setup failure. The result only covers the provided fixture and explicit invariants.
