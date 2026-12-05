---
name: pytest-rounding-contract-review
description: Audit a pure decimal rounding table with the reviewed native pytest parameterized fixture.
license: MIT
---

1. Confirm the requested check is a synthetic or redacted table of decimal cases. Each case contains input as a decimal string, mode as half-even or half-up, and expected as a string with two decimal places. Include a tie and a negative value.
2. Verify the private pytest runtime's wheel pins. In a read-only, no-network sandbox with a ten-second limit, run its Python with -I -B on tools/pytest-rounding-contract/check.py WORKSPACE CASE_TABLE. The adapter collects the fixed F1 Decimal fixture in disposable storage with project configuration and plugins disabled.
3. Exit 0 accepts every parameter, exit 1 reports the failing parameter names, and exit 2 reports invalid inputs or an unexecuted fixture. Report the case identifiers and expected rounding rule. Protect the actual values.
4. The result checks the table against Python Decimal semantics. Comparing application implementation requires a separate authorized unit-test scope.
