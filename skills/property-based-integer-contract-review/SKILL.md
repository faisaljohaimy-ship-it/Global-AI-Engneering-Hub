---
name: property-based-integer-contract-review
description: Use bounded Hypothesis generation and shrinking to check that exactly one rule owns each integer in a declarative bucket contract.
license: MIT
---

1. Confirm the authorized, synthetic or redacted contract is pure data. Describe the inclusive integer domain and the expected ownership rule, including boundary cases. Use JSON with domain as a two-integer array and buckets as an array of two-integer ranges.
2. Prepare the reviewed runtime from `tools/hypothesis-integer-contract/requirements.lock`. In a read-only, no-network sandbox with an eight-second time limit, run its Python with `-I -B` on `tools/hypothesis-integer-contract/check.py WORKSPACE CONTRACT_JSON`. The runner takes no module, import path or executable from the project.
3. Exit 1 identifies a counterexample and how many buckets own it. Re-run it to confirm the minimized example and preserve the smallest case as a fixture. Exit 0 means none of the sampled values falsified the property. Exit 2 means the inputs were unusable.
4. Use the failing input as a starting point for review. Sampling does not establish exhaustive coverage, and a pure bucket contract covers neither service behavior nor integration state.
