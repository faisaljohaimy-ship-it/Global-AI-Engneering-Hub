# Bounded Z3 allocation check

Check whether all items can be placed in capacity-constrained bins using Z3. Each item is indivisible and assigned to exactly one bin. A satisfying result includes a separate capacity check of the solver's witness. An unsatisfiable result can occur even when aggregate capacity is sufficient.

## Input and replay

Use synthetic JSON under an approved fixture directory. The fixture contains 1–8 `demands`, 1–4 `capacities`, and an `expected` value of `sat` or `unsat`. Each demand and capacity is an integer from 1 to 64. The whole document is at most 4096 bytes.

```json
{"demands":[3,3,2],"capacities":[4,4],"expected":"unsat"}
```

Save the exact Linux x86_64 `z3_solver-5.5.0.0-py3-none-manylinux_2_27_x86_64.whl` in the approved artifact directory. Its SHA-256 appears in [requirements.lock](requirements.lock). The checker uses the reviewed CPython 3.12.14 executable and requires Linux `bubblewrap` and `prlimit`. [PyPI release files](https://pypi.org/project/z3-solver/5.5.0.0/#files)

```sh
python3 -I -B tools/z3-bounded-allocation/check.py --wheel "$F1_Z3_WHEEL" \
  --workspace "$AUTHORIZED_FIXTURES" --fixture capacities.json
python3 -I -B scripts/probe_z3_bounded_allocation.py --wheel "$F1_Z3_WHEEL"
```

Exit 0 means the solver matched the expected result. Exit 1 means a conclusive result differed from the expectation. Exit 2 means the checker refused input, the runtime pin, or an inconclusive result.

The checker authenticates the wheel by digest, stages its fixed Python modules and one native library directly in a temporary filesystem, and runs Z3 inside a distinct network namespace with an empty inherited environment. It passes only validated fixture values to a fixed `QF_LIA` model, with solver, process CPU, address space, and wall-time limits. Input files are read-only. The replay covers feasible and infeasible inputs, a deliberate mismatch, unsupported types and schema fields, and unavailable or out-of-scope paths.

## Publisher and runtime scope

Z3 is distributed by the Z3 Theorem Prover Project under the MIT license, copyright Microsoft Corporation. The reviewed publication is Z3 `5.5.0` at source commit `a73b5d76aeb833b3e5a7cc4be0d5d4a300994b6c`. Its official PyPI build published the artifact as version `5.5.0.0`. [Pinned source and license](https://github.com/Z3Prover/z3/blob/a73b5d76aeb833b3e5a7cc4be0d5d4a300994b6c/LICENSE.txt) · [PyPI publication attestations](https://pypi.org/integrity/z3-solver/5.5.0.0/z3_solver-5.5.0.0-py3-none-manylinux_2_27_x86_64.whl/provenance)

The reviewed artifact includes native code. The acceptance evidence records the loaded library digests and the scope of publisher and host advisory checks for the isolated synthetic replay.
