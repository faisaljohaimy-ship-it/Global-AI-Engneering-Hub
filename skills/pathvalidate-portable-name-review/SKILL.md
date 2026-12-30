---
name: pathvalidate-portable-name-review
description: Verify portable release artifact basenames and compare them under an explicit Unicode collision policy using pathvalidate.
---

Use `tools/portable-filename-contract/check.py` for an explicit portability
review of a bounded set of synthetic artifact names. Pass the approved names
and expected Boolean results on standard input. Report invalid names by index
and record whether accepted names collide under NFC and Unicode case folding.

The check classifies strings with a fixed universal filename policy. It never
opens, creates or renames the candidate paths. Filesystem-specific collation,
full path traversal and device behavior are outside the tested scope.
