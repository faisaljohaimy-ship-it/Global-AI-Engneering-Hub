# Synthetic ONNX MatMul shape inference

This checker builds one rank-two `MatMul` graph in memory. The first input
has a named batch dimension, and the graph has no weight values or
initializers. The pinned ONNX library infers the float32 output shape. The
report gives the observed shape or an incompatible-dimensions outcome.

```json
{
  "batch_name": "batch",
  "left_width": 3,
  "right_height": 3,
  "right_width": 5,
  "expected": {"outcome": "inferred", "shape": ["batch", 5]}
}
```

Use one regular JSON fixture of up to 4 KiB in the authorized workspace. Static
dimensions range from 1 to 1024. To check rejection of conflicting inner
dimensions, set the expected outcome to `incompatible` and the shape to
`null`. Model input is limited to the descriptions in this fixture. The check
uses strict compile-time shape inference with data propagation disabled.

Install the exact Linux x86_64 CPython 3.12 wheels with the offline pins in
`requirements.lock`. Run the reviewed Python with read-only source mounts and
the network disabled. Select the pure Python protobuf implementation for the
reviewed environment.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python \
  "$REVIEWED_PYTHON" -I -B tools/onnx-matmul-shape/check.py WORKSPACE FIXTURE.json
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python \
  "$REVIEWED_PYTHON" -I -B scripts/probe_onnx_matmul_shape.py
```

Exit 0 matches the expected result, exit 1 reports a mismatch and exit 2
refuses the fixture or runtime. [Publisher source](https://github.com/onnx/onnx/tree/e1ac8e74b620bbdc7ba07f0440806bd93f651a28) · [PyPI release](https://pypi.org/project/onnx/1.23.2/)
