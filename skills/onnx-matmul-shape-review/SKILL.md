---
name: onnx-matmul-shape-review
description: Verify compile-time ONNX MatMul shape inference on a synthetic rank-two graph with a named batch dimension.
license: MIT
---

1. Use the scoped JSON fixture documented in [the checker](../../tools/onnx-matmul-shape/README.md). Supply only synthetic dimension names and integer dimensions.
2. Use the reviewed offline wheels and run `python -I -B tools/onnx-matmul-shape/check.py WORKSPACE FIXTURE.json` in the isolated runtime.
3. Report the inferred symbolic and static dimensions or the incompatibility outcome. Exit 0 matches the expected result, exit 1 reports a mismatch and exit 2 refuses the fixture or runtime.
4. Keep the evidence scoped to compile-time shape inference on the internally generated `MatMul` graph.
