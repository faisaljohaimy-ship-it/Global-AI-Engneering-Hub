"""Check a bounded synthetic RFC 6902 patch and its expected atomic outcome."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import re
import stat


MAX_FIXTURE = 16_384
MAX_OPERATIONS = 24
VERSIONS = {"jsonpatch": "1.48", "jsonpointer": "3.12"}
OPERATION_KEYS = {
    "add": {"op", "path", "value"},
    "remove": {"op", "path"},
    "replace": {"op", "path", "value"},
    "move": {"op", "path", "from"},
    "copy": {"op", "path", "from"},
    "test": {"op", "path", "value"},
}
OUTCOMES = {"applied", "test-failed", "conflict"}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError("non-finite JSON value")


def read_fixture(workspace, name):
    if Path(name).name != name or not name.endswith(".json"):
        raise ValueError("use one relative JSON filename in the authorized workspace")
    directory = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FIXTURE:
                raise ValueError("expected a single-link regular fixture up to 16 KiB")
            raw = stream.read(MAX_FIXTURE + 1)
    finally:
        os.close(directory)
    if len(raw) > MAX_FIXTURE:
        raise ValueError("fixture exceeded 16 KiB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=invalid_constant)


def validate_pointer(pointer):
    if (not isinstance(pointer, str) or not pointer.startswith("/") or len(pointer) > 256
            or pointer.count("/") > 12 or re.search(r"~(?![01])", pointer)):
        raise ValueError("expected a bounded, non-root RFC 6901 pointer")


def validate(fixture):
    if not isinstance(fixture, dict) or set(fixture) != {"document", "patch", "expected"}:
        raise ValueError("expected document, patch, and expected fields")
    document, operations, expected = fixture["document"], fixture["patch"], fixture["expected"]
    if (not isinstance(expected, dict) or set(expected) != {"outcome", "document"}
            or expected["outcome"] not in OUTCOMES or not isinstance(document, (dict, list))
            or type(document) is not type(expected["document"])):
        raise ValueError("expected an outcome and two matching root container types")
    if not isinstance(operations, list) or not 1 <= len(operations) <= MAX_OPERATIONS:
        raise ValueError("expected 1 to 24 patch operations")
    for operation in operations:
        if not isinstance(operation, dict) or set(operation) != OPERATION_KEYS.get(operation.get("op")):
            raise ValueError("unsupported operation or operation fields")
        validate_pointer(operation["path"])
        if "from" in operation:
            validate_pointer(operation["from"])
    if sum(operation["op"] == "copy" for operation in operations) > 1:
        raise ValueError("at most one copy operation is allowed")

    pending = [(fixture, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 24 or isinstance(value, float) and not math.isfinite(value):
            raise ValueError("fixture exceeds the nesting or finite-number limit")
        if isinstance(value, dict):
            pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    return document, operations, expected


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("ascii")


def evaluate(document, operations, expected):
    if any(version(package) != pin for package, pin in VERSIONS.items()):
        raise ValueError("expected the reviewed jsonpatch and jsonpointer versions")
    import jsonpatch

    before = canonical(document)
    try:
        result = jsonpatch.apply_patch(document, operations, in_place=True, atomic=True)
        outcome = "applied"
    except jsonpatch.JsonPatchTestFailed:
        result, outcome = document, "test-failed"
    except jsonpatch.JsonPatchConflict:
        result, outcome = document, "conflict"
    except jsonpatch.JsonPatchException as error:
        raise ValueError("JSON Patch rejected the operation syntax") from error
    after = canonical(result)
    rollback = None if outcome == "applied" else before == after
    matched = outcome == expected["outcome"] and after == canonical(expected["document"]) and rollback is not False
    return (0 if matched else 1), {
        "version": VERSIONS["jsonpatch"], "outcome": outcome, "matched": matched,
        "operations": len(operations), "rollback_verified": rollback,
        "before_sha256": sha256(before).hexdigest(), "result_sha256": sha256(after).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture")
    args = parser.parse_args()
    try:
        code, result = evaluate(*validate(read_fixture(args.workspace, args.fixture)))
    except (ImportError, OSError, RecursionError, TypeError, ValueError):
        parser.exit(2, "Invalid scoped JSON Patch fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
