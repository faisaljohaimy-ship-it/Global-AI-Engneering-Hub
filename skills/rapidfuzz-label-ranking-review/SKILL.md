---
name: rapidfuzz-label-ranking-review
description: Check the expected ranking of synthetic labels using compiled RapidFuzz Levenshtein distance and deterministic ties.
license: MIT
---

1. Supply an authorized synthetic JSON fixture with a `query`, two to eight candidate `labels`, the `expected_order` permutation of zero-based candidate indices, and `expected_distances` in that order. Use plain labels of up to 64 code points, distinct after NFC normalization.
2. Verify the reviewed RapidFuzz wheel and its host library closure. In the read-only no-network environment, use the pinned Python with `-I -B tools/rapidfuzz-label-ranking/check.py WORKSPACE FIXTURE_JSON`. This operation uses unit-cost Unicode Levenshtein distance and breaks equal-distance ties by original index.
3. Report the native ranking and distances using indices only. Exit 0 matches the expectation, exit 1 reports a ranking or distance mismatch, and exit 2 reports invalid input or unavailable reviewed execution.
