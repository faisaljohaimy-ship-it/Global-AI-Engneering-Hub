---
name: frontend-bundle-budget-review
description: Audit the size of a minified browser JavaScript bundle against an agreed byte limit with pinned esbuild.
---

1. Confirm the authorized preview source directory, JavaScript or TypeScript entry point, and uncompressed byte budget. Prepare an approved local checkout without credentials or private environment files.
2. Make the [reviewed esbuild runtime](../../tools/esbuild-bundle-budget/README.md) available in the local environment. Run `python3 tools/esbuild-bundle-budget/check.py --binary <reviewed-esbuild> --workspace <authorized-dir> --entry <relative-entry> --max-bytes <limit>`.
3. Report the measured bundle size, byte budget, and exit status. Exit 1 indicates an oversized bundle. Exit 2 indicates the measurement is unavailable. Compare baselines made with the same target and options.
4. Limit interpretation to the local, minified, uncompressed ES2022 JavaScript bundle. Use the actual project's build and delivery measurements when assessing compressed transfer, lazy chunks, CSS, or a different target.
