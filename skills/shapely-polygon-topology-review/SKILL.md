---
name: shapely-polygon-topology-review
description: Verify Shapely topology predicates for a synthetic XY point and a fixed polygon with a hole.
license: MIT
---

1. Use one approved local JSON file with a `point` of two integers between −16 and 16 and an `expected` category. The fixed test polygon is the square from XY (0, 0) to (12, 12) with a square hole from (4, 4) to (8, 8).
2. Run `$REVIEWED_PYTHON -I -B tools/shapely-polygon-topology/check.py WORKSPACE FIXTURE_JSON` using the reviewed wheels in a read-only, network-disabled sandbox.
3. Report the observed category and the native `contains`, `covers`, and `touches` predicates. Exit 0 confirms the expectation, exit 1 reports a mismatch, and exit 2 refuses unsupported input or unavailable reviewed execution.
