---
name: toml-config-preservation-review
description: Verify that a proposed edit to one existing TOML build configuration scalar preserves comments, ordering and unrelated settings. Use for a TOML comment or formatting preservation audit.
license: MIT
---

1. Identify the authorized fixture directory, baseline and candidate `.toml` files, and the one dotted path to an existing scalar. Confirm the intended new string, integer or Boolean value. Preserve its original type.
2. Run the reviewed TOML Kit environment from `tools/toml-config-preservation/requirements.lock`, with the checkout read-only and network unavailable. The checker parses both files, generates the one expected edit in memory, and compares the proposed bytes:

   ```sh
   "$F1_TOMLKIT_PYTHON" -I -B tools/toml-config-preservation/check.py \
     --workspace "$AUTHORIZED_FIXTURE_DIR" baseline.toml candidate.toml \
     --key build.mode --value-json '"fast"'
   ```

3. Report the exact candidate hash and decision. Exit 0 means the bytes match the expected single edit. Exit 1 means the candidate differs. Exit 2 means the audit could not complete. Verify any setting behavior separately through a build test.
