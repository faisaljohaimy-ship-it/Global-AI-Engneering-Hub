---
name: hyperfine-fixed-benchmark-review
description: Verify Hyperfine iteration counts for a fixed offline synthetic byte-count workload.
license: MIT
---

1. Prepare a small authorized JSON fixture with `runs` and `expected_runs`, each an integer from 2 to 6. Obtain the [reviewed Hyperfine release](../../tools/hyperfine-fixed-benchmark/README.md).
2. Measure the fixed local workload.

   ```sh
   python3 -I -S -B tools/hyperfine-fixed-benchmark/check.py --hyperfine "$F1_HYPERFINE" --workspace "$AUTHORIZED_FIXTURES" fixture.json
   ```

3. Report the observed and expected run counts or the refusal. Exit 0 matches, exit 1 is a count mismatch, and exit 2 is a refusal. Report successful execution within the isolated workload without drawing conclusions about host performance.
