---
name: pnpm-workspace-lock-review
description: Check a synthetic pnpm workspace lockfile against the expected direct workspace links without installing dependencies.
license: MIT
---

1. Use one approved synthetic `pnpm-lock.yaml` and a JSON contract containing `packages`. Each package slug maps to a numeric `version` and a `links` array of local package slugs. The checker represents each package at `packages/<slug>` and compares the resolved direct links that pnpm lists for those importers.
2. Use the reviewed `pnpm` runtime from `tools/pnpm-workspace-lock-contract/README.md`:

   ```sh
   python3 -I -B tools/pnpm-workspace-lock-contract/check.py --workspace "$AUTHORIZED_FIXTURES" \
     --pnpm "$F1_PNPM" --contract workspace-contract.json pnpm-lock.yaml
   ```

3. Report the lockfile digest and mismatched importer names. Exit 0 means the direct workspace links matched, 1 means some differed, and 2 means scope, input or runtime prevented the audit. The check uses an empty no-network sandbox with generated workspace manifests and pnpm's lockfile-only listing command.
