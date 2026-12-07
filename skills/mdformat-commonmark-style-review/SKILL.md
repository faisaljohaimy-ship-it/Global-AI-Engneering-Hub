---
name: mdformat-commonmark-style-review
description: Verify a bounded synthetic CommonMark formatting contract with a pinned offline mdformat profile.
---

Use the reviewed `tools/mdformat-commonmark-contract/check.py` runner on an
explicit approved synthetic fixture. Compare whether the input is canonical
and whether the formatted digest matches the supplied expectation. Keep code
fences and all links as data. Apply no formatting writes during an audit.
