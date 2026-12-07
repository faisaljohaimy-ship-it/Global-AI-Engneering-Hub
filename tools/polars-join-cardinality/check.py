"""Check the one-to-many cardinality of two bounded synthetic Polars key columns."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat


VERSION = "2.2.0"
MAX_BYTES = 8192


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate join fixture JSON key")
        result[key] = value
    return result


def load_values(workspace, name):
    workspace = workspace.resolve(strict=True)
    source = (workspace / name).resolve(strict=True)
    if not source.is_relative_to(workspace) or source.suffix != ".json":
        raise ValueError("expected a JSON fixture under the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a regular fixture up to 8 KiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("fixture grew beyond 8 KiB")
    parsed = json.loads(content.decode("utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(parsed, dict) or set(parsed) != {"left", "right"}:
        raise ValueError("expected left and right integer key lists")
    for entries in parsed.values():
        if (not isinstance(entries, list) or not 1 <= len(entries) <= 64
                or any(type(entry) is not int or not 1 <= entry <= 1_000_000 for entry in entries)):
            raise ValueError("expected 1–64 positive integer keys per side")
    return parsed["left"], parsed["right"]


def evaluate(left, right):
    if version("polars") != VERSION or version("polars-runtime-32") != VERSION:
        raise ValueError("expected the reviewed Polars/runtime-32 closure")
    import polars as pl

    if pl.get_index_type() != pl.UInt32:
        raise ValueError("expected the pinned Polars 32-bit-index runtime")
    left_frame = pl.DataFrame({"key": left}, schema={"key": pl.Int64})
    right_frame = pl.DataFrame({"key": right}, schema={"key": pl.Int64})
    result = {"version": VERSION, "cardinality": "1:m", "left_rows": left_frame.height, "right_rows": right_frame.height}
    try:
        joined = left_frame.join(right_frame, on="key", how="inner", validate="1:m")
    except pl.exceptions.ComputeError as error:
        if "join keys did not fulfill 1:m validation" not in str(error):
            raise ValueError("Polars could not complete the fixed join") from error
        return 1, {**result, "status": "cardinality-mismatch", "joined_rows": None}
    return 0, {**result, "status": "passed", "joined_rows": joined.height}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(*load_values(args.workspace, args.fixture))
    except (ImportError, OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
