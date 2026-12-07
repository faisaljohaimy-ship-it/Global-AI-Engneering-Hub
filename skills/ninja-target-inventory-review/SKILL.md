---
name: ninja-target-inventory-review
description: Audit the output target names in one standalone Ninja manifest without building targets or loading nested manifests.
---

1. Confirm the authorized standalone `build.ninja` file and expected output targets in a JSON array.
2. Use the [reviewed Ninja executable](../../tools/ninja-target-inventory/README.md). Run `python3 tools/ninja-target-inventory/check.py --binary <reviewed-ninja> --workspace <authorized-dir> --manifest <relative-build.ninja> --expected <relative-targets.json>`.
3. Report missing and unexpected targets. Exit 0 means the target names match. Exit 1 reports drift. Exit 2 indicates an invalid, unsupported or unavailable manifest.
4. Apply the result to the declared target names. Build execution, dependency freshness, recipe correctness and produced output require separate tests.
