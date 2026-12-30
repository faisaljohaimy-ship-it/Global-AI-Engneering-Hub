---
name: go-module-toolchain-review
description: Audit an authorized go.mod for exact Go and toolchain pins and local filesystem replacement directives.
---

1. Confirm the authorized go.mod and the intended Go patch version.
2. Use the [reviewed Go executable](../../tools/go-module-toolchain/README.md) to run `python3 tools/go-module-toolchain/check.py --binary <reviewed-go> --workspace <authorized-dir> --entry <relative-go.mod> --target <version>`.
3. Report the parsed Go and toolchain directives and any unversioned local replacements. Exit 0 means both exact pins match and no local replacements were found, exit 1 reports drift, and exit 2 reports invalid or unavailable input.
4. Keep the check to the module file. Dependency resolution, build reproducibility and runtime compatibility require separate evidence.
