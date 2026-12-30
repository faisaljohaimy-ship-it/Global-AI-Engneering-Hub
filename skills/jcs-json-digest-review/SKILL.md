---
name: jcs-json-digest-review
description: Verify the canonical SHA-256 digest of a bounded authorized JSON fixture with the reviewed RFC 8785 JCS library.
license: MIT
---

1. Choose one authorized synthetic JSON fixture of at most 16 KiB under the approved workspace. For comparison, obtain the expected lowercase SHA-256 from reviewed evidence.
2. Use the [reviewed RFC 8785 wheel](../../tools/jcs-json-digest/README.md).

   ```sh
   python3 -I -B tools/jcs-json-digest/check.py --wheel "$F1_JCS_WHEEL" \
     --workspace "$AUTHORIZED_FIXTURES" --fixture input.json --expected-sha256 "$EXPECTED_SHA256"
   ```

3. Report the digest and byte count. Exit 0 means the digest was computed or matched, exit 1 means it differed from the supplied digest, and exit 2 means the fixture or runtime was refused. The child uses canonicalization as a data transform and keeps the original fixture unchanged.
