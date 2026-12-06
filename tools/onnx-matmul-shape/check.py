"""Verify static shape inference on one internally built ONNX MatMul graph."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat


PINS = {
    "onnx": "1.23.2",
    "numpy": "2.5.5",
    "protobuf": "7.36.2",
    "typing-extensions": "4.16.0",
    "ml-dtypes": "0.7.0",
}
MAX_BYTES = 4096
MAX_DIMENSION = 1024
SYMBOL = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
FIXTURE_FIELDS = {"batch_name", "left_width", "right_height", "right_width", "expected"}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError("nonstandard JSON literal")


def read_fixture(workspace, entry):
    if entry.is_absolute() or ".." in entry.parts or entry.suffix != ".json":
        raise ValueError("expected a relative JSON fixture")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(workspace.resolve(strict=True), flags)
    try:
        for part in entry.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        with os.fdopen(os.open(entry.name, flags, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                raise ValueError("expected one independently stored regular file up to 4 KiB")
            contents = stream.read(MAX_BYTES + 1)
    finally:
        os.close(directory)
    if len(contents) > MAX_BYTES:
        raise ValueError("fixture exceeded 4 KiB")
    return json.loads(contents.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=invalid_constant)


def is_symbol(value):
    return isinstance(value, str) and SYMBOL.fullmatch(value) is not None


def is_dimension(value):
    return type(value) is int and 1 <= value <= MAX_DIMENSION


def validate(fixture):
    if not isinstance(fixture, dict) or set(fixture) != FIXTURE_FIELDS:
        raise ValueError("expected only a synthetic symbolic batch and static MatMul dimensions")
    if not is_symbol(fixture["batch_name"]):
        raise ValueError("expected a bounded dimension symbol")
    if not all(is_dimension(fixture[name]) for name in ("left_width", "right_height", "right_width")):
        raise ValueError("expected static integer dimensions from 1 to 1024")
    expected = fixture["expected"]
    if not isinstance(expected, dict) or set(expected) != {"outcome", "shape"}:
        raise ValueError("expected an inference outcome and shape")
    outcome, shape = expected["outcome"], expected["shape"]
    if outcome == "incompatible" and shape is None:
        return fixture
    if (outcome != "inferred" or not isinstance(shape, list) or len(shape) != 2
            or not is_symbol(shape[0]) or not is_dimension(shape[1])):
        raise ValueError("expected a symbolic and static shape or an incompatible outcome with a null shape")
    return fixture


def evaluate(fixture):
    if any(version(package) != pinned for package, pinned in PINS.items()):
        raise ValueError("the reviewed ONNX runtime pins are unavailable")
    from onnx import TensorProto, helper, shape_inference

    batch, left, right, columns = (fixture[key] for key in ("batch_name", "left_width", "right_height", "right_width"))
    graph = helper.make_graph(
        [helper.make_node("MatMul", ["X", "W"], ["Y"])], "synthetic_matmul",
        [helper.make_tensor_value_info("X", TensorProto.FLOAT, [batch, left]),
         helper.make_tensor_value_info("W", TensorProto.FLOAT, [right, columns])],
        [helper.make_tensor_value_info("Y", TensorProto.FLOAT, None)],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)], ir_version=8)
    try:
        inferred = shape_inference.infer_shapes(model, check_type=True, strict_mode=True, data_prop=False)
    except shape_inference.InferenceError as error:
        if left == right:
            raise ValueError("unexpected ONNX inference failure") from error
        actual = {"outcome": "incompatible", "shape": None}
        element_type = None
    else:
        tensor = inferred.graph.output[0].type.tensor_type
        if tensor.elem_type != TensorProto.FLOAT or not tensor.HasField("shape") or len(tensor.shape.dim) != 2:
            raise ValueError("ONNX did not produce a rank-two float shape")
        rows, columns = tensor.shape.dim
        if not rows.HasField("dim_param") or not columns.HasField("dim_value"):
            raise ValueError("ONNX did not preserve the symbolic and static dimension forms")
        actual = {"outcome": "inferred", "shape": [rows.dim_param, columns.dim_value]}
        element_type = "float32"
    matched = actual == fixture["expected"]
    return int(not matched), {"status": "matched" if matched else "mismatch", "version": PINS["onnx"],
                              "graph": "synthetic-rank-two-matmul", "opset": 18, "element_type": element_type, **actual}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(validate(read_fixture(args.workspace, args.fixture)))
    except (ImportError, OSError, RecursionError, ValueError):
        parser.exit(2, "Invalid scoped ONNX fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
