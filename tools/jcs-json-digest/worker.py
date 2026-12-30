"""Canonicalize one JSON value in a sealed offline interpreter."""

from decimal import Decimal
from hashlib import sha256
import json
import math
import sys


INPUT_LIMIT = 16 * 1024
MAX_SAFE_INTEGER = (1 << 53) - 1


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate object member")
        result[key] = value
    return result


def nonstandard(_):
    raise ValueError("non-finite number")


def binary64(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("number exceeds binary64 range")
    if abs(value) > MAX_SAFE_INTEGER and value.is_integer():
        raise ValueError("integral value exceeds the safe integer domain")
    if value == 0 and Decimal(token) != 0:
        raise ValueError("nonzero number underflows binary64")
    return value


def bounded_depth(root):
    pending = [(root, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 32:
            raise ValueError("document exceeded maximum nesting depth")
        if isinstance(value, dict):
            pending.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            pending.extend((child, depth + 1) for child in value)


def main():
    sys.path.insert(0, "/tool/rfc8785.whl")
    import rfc8785

    if rfc8785.__version__ != "0.1.4":
        return 3
    try:
        raw = sys.stdin.buffer.read(INPUT_LIMIT + 1)
        if not 1 <= len(raw) <= INPUT_LIMIT:
            return 2
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                              parse_constant=nonstandard, parse_float=binary64)
        bounded_depth(document)
        canonical = rfc8785.dumps(document)
    except (ValueError, ArithmeticError, RecursionError):
        return 2
    print(json.dumps({"version": rfc8785.__version__, "canonical_bytes": len(canonical),
                      "canonical_sha256": sha256(canonical).hexdigest()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
