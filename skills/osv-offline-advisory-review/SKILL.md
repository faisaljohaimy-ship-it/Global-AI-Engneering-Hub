---
name: osv-offline-advisory-review
description: Compare explicit synthetic npm and PyPI package versions against two pinned public OSV advisory records without networking or running dependencies.
license: MIT
---

1. Prepare one authorized synthetic inventory JSON file with `packages`, one record for PyPI `idna` and one for npm `semver`. Each record has `ecosystem`, `name` and numeric release `version`. This workflow tests the two advisory records documented in `tools/osv-offline-advisory-snapshot/README.md`.
2. Run the reviewed scanner and metadata snapshot in the isolated adapter:

   ```sh
   python3 -I -B tools/osv-offline-advisory-snapshot/check.py --workspace "$AUTHORIZED_FIXTURES" \
     --scanner "$F1_OSV_SCANNER" --advisories "$F1_OSV_RECORDS" inventory.json
   ```

3. Report the exact matched advisory IDs and the two-record scope. Exit 0 means neither coordinate matched those records, 1 means at least one match, and 2 means the audit could not complete. The result applies only to the selected records. It does not execute packages, scan a checkout or query a registry.
