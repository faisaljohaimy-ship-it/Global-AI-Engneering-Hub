---
name: z3-bounded-allocation-review
description: Audit whether a small authorized synthetic resource allocation fits fixed capacities with a pinned offline Z3 solver.
license: MIT
---

1. Reduce the synthetic problem to 1–8 indivisible positive integer `demands` and 1–4 bin `capacities`. Use values from 1 to 64. Set the expected decision to `sat` or `unsat` from the engineering requirement.
2. Run the pinned [Z3 bounded allocation checker](../../tools/z3-bounded-allocation/README.md) on one relative JSON file under the authorized fixture directory. Supply the reviewed wheel and interpreter. Keep the isolated runner and all bounds enabled.

   ```sh
   python3 -I -B tools/z3-bounded-allocation/check.py --wheel "$F1_Z3_WHEEL" \
     --workspace "$AUTHORIZED_FIXTURES" --fixture capacities.json
   ```

3. Report expected and actual decisions, whether a feasible witness passed its capacity check, and the mismatch or refusal when present. Use numerical synthetic fixtures and preserve input bytes.
