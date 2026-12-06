---
name: pint-unit-conversion-review
description: Check expected decimal unit conversion or dimensional incompatibility using the pinned Pint registry and a fixed unit set.
license: MIT
---

1. Supply a small authorized synthetic JSON fixture with a plain decimal string `value`, a `from_unit`, a `to_unit`, and an `expected` object with fields `outcome` and `value`. Choose units from `meter`, `centimeter`, `kilometer`, `second`, `millisecond`, `gram`, and `kilogram`.
2. Use `"converted"` with a decimal string for a compatible pair. Use `"incompatible"` with `null` for an expected dimensionality refusal. Verify the reviewed runtime and run `$REVIEWED_PYTHON -I -B tools/pint-unit-conversion/check.py WORKSPACE FIXTURE_JSON` in a read-only no-network sandbox.
3. Report the observed outcome and value. Exit 0 matches the expectation, exit 1 reports a mismatch, and exit 2 reports invalid input or unavailable reviewed execution.
