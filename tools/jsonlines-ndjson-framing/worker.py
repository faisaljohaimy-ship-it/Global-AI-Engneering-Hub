"""Validate physical NDJSON framing and count without emitting record contents."""

import codecs
from importlib.metadata import version
from io import BytesIO
import json
import socket
import sys


MAX_ROWS = 100
MAX_ROW_BYTES = 2048


class FramingError(ValueError):
    def __init__(self, line, reason):
        self.line = line
        self.reason = reason


def physical_lines(data):
    if not data or not data.endswith(b"\n"):
        raise FramingError(data.count(b"\n") + 1, "missing-terminal-lf")
    for number, raw in enumerate(BytesIO(data), 1):
        if number > MAX_ROWS or len(raw) > MAX_ROW_BYTES:
            raise FramingError(number, "row-bound-exceeded")
        content = raw[:-1].removesuffix(b"\r")
        if not content.strip():
            raise FramingError(number, "blank-row")
        if content.startswith((codecs.BOM_UTF8, b"\x1e")) or b"\r" in content:
            raise FramingError(number, "invalid-row-framing")
        yield raw


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON object key")
    return result


def reject_constant(_):
    raise ValueError("Invalid JSON numeric constant")


def load_row(text):
    return json.loads(text, object_pairs_hook=distinct_keys, parse_constant=reject_constant)


def evaluate(expected, wheels):
    sys.path[:0] = [f"/wheels/{wheel}" for wheel in wheels]
    import jsonlines

    if version("jsonlines") != "4.0.0" or version("attrs") != "26.1.0":
        raise RuntimeError("Unexpected reviewed package version")
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected an isolated loopback-only network namespace")
    data = sys.stdin.buffer.read(64 * 1024 + 1)
    report = {"version": "4.0.0", "expected_rows": expected, "network_interfaces": ["lo"]}
    count = 0
    try:
        with jsonlines.Reader(physical_lines(data), loads=load_row) as reader:
            for _ in reader.iter(type=dict, skip_empty=False, skip_invalid=False):
                count += 1
    except FramingError as error:
        return 1, {**report, "status": "invalid-ndjson", "line": error.line, "reason": error.reason}
    except jsonlines.InvalidLineError as error:
        return 1, {**report, "status": "invalid-ndjson", "line": error.lineno, "reason": "invalid-object-row"}
    except RecursionError:
        return 1, {**report, "status": "invalid-ndjson", "line": count + 1, "reason": "nesting-bound-exceeded"}
    matched = count == expected
    return int(not matched), {
        **report, "status": "matched" if matched else "row-count-mismatch", "observed_rows": count,
    }


if __name__ == "__main__":
    status, result = evaluate(int(sys.argv[1]), sys.argv[2:])
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(status)
