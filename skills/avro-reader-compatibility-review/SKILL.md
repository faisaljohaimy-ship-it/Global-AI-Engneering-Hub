---
name: avro-reader-compatibility-review
description: Audit writer-to-reader compatibility of two local flat Avro schemas and identify reader changes that break older records.
license: MIT
---

1. Confirm which schema wrote the existing records and which schema will read them. Use two authorized, synthetic or redacted .avsc files under 64 KiB with one to 32 primitive fields, optionally using a null-first primitive union.
2. Verify the private Apache Avro runtime pin. In a read-only, no-network sandbox with a ten-second limit, run the reviewed Python with -I -B on tools/avro-reader-compatibility/check.py WORKSPACE --writer BASE --reader REVISION.
3. Report the direction, rules and locations. Exit 0 means the reader schema accepts the writer schema, exit 1 reports an incompatibility, and exit 2 means unusable input or scope. For independent checks in both directions, swap the schema arguments and record a separate result.
4. The checker uses schema definitions only. It does not inspect record contents, access a schema registry or verify an application deployment.
