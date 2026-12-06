---
name: freezegun-clock-restoration-review
description: Verify a frozen UTC clock, manual advance, and restoration after a synthetic Freezegun fixture.
license: MIT
---

1. Prepare one small authorized JSON file with `start_utc`, `advance_seconds`, `expected_utc`, and `exit_mode`. Use second-precision UTC labels ending in `Z`, an integer advance from 0 to 86400 seconds, and `normal` or `exception` exit.
2. Prepare the [reviewed official wheels](../../tools/freezegun-clock-contract/README.md). Run `python3 -I -S -B tools/freezegun-clock-contract/check.py --workspace WORKSPACE --runtime WHEELS fixture.json`.
3. Report the observed UTC endpoint, measured clock advances, and reference restoration. Exit 0 matches the fixture, exit 1 reports a mismatch, and exit 2 means input or execution was refused or unavailable.
4. Scope the conclusion to the dedicated worker process and the observed UTC clock functions. Application time behavior and local timezone transitions require their own tests.
