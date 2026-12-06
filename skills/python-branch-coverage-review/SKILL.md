---
name: python-branch-coverage-review
description: Review Python branch coverage against statement coverage on a reviewed synthetic decision fixture.
license: MIT
---

1. Confirm the request is to assess the bundled synthetic retry decision. Use a JSON array of synthetic HTTP status integers between 100 and 599. Include 503 and a different status for the two outcomes.
2. Verify the private coverage.py runtime's wheel pin. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/python-branch-coverage/check.py WORKSPACE CASE_TABLE. The tool only traces the fixed fixture and ignores project coverage configuration.
3. Compare covered statements and branch directions separately. Exit 0 means both directions ran, exit 1 means one or more directions are missing, and exit 2 means unusable inputs or tracing. Add a synthetic case that exercises the missing outcome and rerun.
4. Report actual counts and fixture scope. Coverage measures executed control flow, not application correctness or source outside the fixed fixture.
