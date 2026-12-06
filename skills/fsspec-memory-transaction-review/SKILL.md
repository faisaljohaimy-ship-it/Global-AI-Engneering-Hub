---
name: fsspec-memory-transaction-review
description: Verify create and replace visibility on commit and rollback with a pinned offline fsspec MemoryFileSystem fixture.
license: BSD-3-Clause
---

1. Choose one synthetic `commit` or `rollback` fixture with 1–16 integer bytes and the expected create and replace states. Keep the fixture directly under the approved workspace.
2. Follow the [pinned local checker](../../tools/fsspec-memory-transaction/README.md) and select the reviewed wheel and interpreter.

   ```sh
   python3 -I -B tools/fsspec-memory-transaction/check.py --workspace "$AUTHORIZED_FIXTURES" \
     --fixture transaction.json --wheel "$F1_FSSPEC_WHEEL"
   ```

3. Report pre-commit visibility, actual and expected outcome, isolation from the second memory instance, and cleanup. Preserve the input bytes.
