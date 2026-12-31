---
name: pyarrow-ipc-roundtrip-review
description: Verify a bounded synthetic Arrow IPC stream preserves dictionary order, nullable values, and the exact field types on replay.
license: MIT
---

1. Use the synthetic `labels`, `values` and `expected` fixture documented in [the checker](../../tools/pyarrow-ipc-roundtrip/README.md).
2. Verify the reviewed PyArrow wheel and run `python -I -B tools/pyarrow-ipc-roundtrip/check.py WORKSPACE FIXTURE.json` in an isolated offline environment.
3. Report the schema and value check, the IPC digest, and the exit status. Exit 0 matches the expected replay, exit 1 indicates a mismatch and exit 2 refuses the fixture or runtime.
4. Keep the evidence scoped to one internally generated in-memory batch of dictionary labels and nullable int64 measurements.
