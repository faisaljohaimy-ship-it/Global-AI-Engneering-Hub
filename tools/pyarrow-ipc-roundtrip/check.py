"""Check one synthetic Arrow IPC stream with nullable dictionary and int64 fields."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat


VERSION = "26.0.1"
MAX_FIXTURE = 16 * 1024
MAX_ROWS = 32
MAX_IPC = 16 * 1024


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError("nonstandard JSON literal")


def read_fixture(workspace, filename):
    if filename.is_absolute() or ".." in filename.parts or filename.suffix != ".json":
        raise ValueError("expected a relative JSON fixture")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(workspace.resolve(strict=True), flags)
    try:
        for part in filename.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        with os.fdopen(os.open(filename.name, flags, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FIXTURE:
                raise ValueError("expected one independently stored regular file up to 16 KiB")
            raw = stream.read(MAX_FIXTURE + 1)
    finally:
        os.close(directory)
    if len(raw) > MAX_FIXTURE:
        raise ValueError("JSON fixture exceeded 16 KiB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=invalid_constant)


def valid_label(value):
    return isinstance(value, str) and value.isprintable() and len(value.encode("utf-8")) <= 64


def validate_columns(labels, values):
    if (not isinstance(labels, list) or not isinstance(values, list)
            or not 1 <= len(labels) == len(values) <= MAX_ROWS):
        raise ValueError("expected two equally sized synthetic columns of 1 to 32 rows")
    if not all(label is None or valid_label(label) for label in labels):
        raise ValueError("expected printable labels of up to 64 UTF-8 bytes or nulls")
    if not all(value is None or type(value) is int and -(2 ** 63) <= value < 2 ** 63 for value in values):
        raise ValueError("expected signed int64 measurements or nulls")


def validate(fixture):
    if not isinstance(fixture, dict) or set(fixture) != {"labels", "values", "expected"}:
        raise ValueError("expected labels, values, and expected fields")
    labels, values, expected = fixture["labels"], fixture["values"], fixture["expected"]
    if not isinstance(expected, dict) or set(expected) != {"labels", "values", "dictionary"}:
        raise ValueError("expected typed replay columns and dictionary ordering")
    validate_columns(labels, values)
    validate_columns(expected["labels"], expected["values"])
    dictionary = expected["dictionary"]
    if (not isinstance(dictionary, list) or len(dictionary) > MAX_ROWS
            or not all(valid_label(item) for item in dictionary) or len(set(dictionary)) != len(dictionary)):
        raise ValueError("expected a bounded series of distinct non-null dictionary labels")
    return labels, values, expected


def evaluate(labels, values, expected):
    if version("pyarrow") != VERSION:
        raise ValueError("expected the reviewed PyArrow release")
    import pyarrow as pa

    if pa.cpp_build_info.version != VERSION:
        raise ValueError("expected the reviewed Arrow C++ release")
    pa.set_cpu_count(1)
    dictionary_type = pa.dictionary(pa.int8(), pa.string())
    schema = pa.schema([pa.field("label", dictionary_type), pa.field("measurement", pa.int64())])
    columns = [pa.array(labels, type=dictionary_type), pa.array(values, type=pa.int64())]
    batch = pa.RecordBatch.from_arrays(columns, schema=schema)
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, schema, options=pa.ipc.IpcWriteOptions(compression=None, use_threads=False)) as writer:
        writer.write_batch(batch)
    stream = sink.getvalue()
    if stream.size > MAX_IPC:
        raise ValueError("internally generated IPC exceeded its byte limit")
    with pa.ipc.open_stream(stream, options=pa.ipc.IpcReadOptions(use_threads=False)) as reader:
        decoded = list(reader)
        preserved = reader.schema.equals(schema)
    if len(decoded) != 1 or not preserved:
        return 1, {"status": "mismatch", "version": VERSION, "batches": len(decoded), "schema_preserved": preserved}

    category, measurement = decoded[0].columns
    actual = {
        "labels": category.to_pylist(), "values": measurement.to_pylist(),
        "dictionary": category.dictionary.to_pylist(),
    }
    differing = sorted(key for key in actual if actual[key] != expected[key])
    return int(bool(differing)), {
        "status": "mismatch" if differing else "matched", "version": VERSION, "differing": differing,
        "schema_preserved": preserved, "batches": len(decoded), "rows": decoded[0].num_rows,
        "dictionary_index_type": str(category.type.index_type), "dictionary_value_type": str(category.type.value_type),
        "measurement_type": str(measurement.type), "dictionary_size": len(actual["dictionary"]),
        "label_nulls": category.null_count, "measurement_nulls": measurement.null_count,
        "ipc_sha256": sha256(stream).hexdigest(), "ipc_bytes": stream.size,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(*validate(read_fixture(args.workspace, args.fixture)))
    except (ImportError, OSError, RecursionError, ValueError):
        parser.exit(2, "Invalid scoped Arrow fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
