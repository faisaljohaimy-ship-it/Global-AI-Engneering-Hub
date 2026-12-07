---
name: networkx-shortest-path-review
description: Verify shortest-path cost and its witness on a small synthetic directed NetworkX graph.
license: MIT
---

1. Prepare one bounded authorized JSON fixture with `nodes`, `edges`, `source`, `target` and `expected_distance`. Use positive integer costs and set the expectation to null when the destination should be unreachable.
2. Prepare the [reviewed NetworkX wheel](../../tools/networkx-shortest-path-check/README.md). Run `python3 -I -S -B tools/networkx-shortest-path-check/check.py --workspace WORKSPACE --runtime WHEELS graph.json`.
3. Report observed distance, witness path and the fixture verdict. Exit 0 matches the fixture. Exit 1 records a disagreement. Exit 2 means the input or runtime was refused or unavailable.
4. Keep the result scoped to the supplied directed weighted graph and the built-in NetworkX backend.
