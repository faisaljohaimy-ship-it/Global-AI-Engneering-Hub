---
name: jsonpointer-rfc6901-review
description: Check RFC 6901 read-only reference resolution against a fixed synthetic JSON document offline.
license: MIT
---

1. Prepare one small authorized JSON fixture containing a JSON Pointer string and an `expected` object. Choose an expected resolved value, an unresolved target, or an invalid pointer. Use the [reviewed official jsonpointer wheel](../../tools/jsonpointer-reference-check/README.md).
2. Run the scoped check.

   ```sh
   python3 -I -S -B tools/jsonpointer-reference-check/check.py --workspace "$AUTHORIZED_FIXTURES" --wheels "$WHEELS" pointer.json
   ```

3. Report the observed outcome and value, or the refusal. Exit 0 matches the expectation, exit 1 reports a mismatch, and exit 2 identifies refused input or unavailable execution. The worker resolves against its fixed synthetic document.
