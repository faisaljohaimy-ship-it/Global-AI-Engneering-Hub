"""Check that one explicit TOML scalar edit preserves the rest of the file byte-for-byte."""

import argparse
from copy import deepcopy
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import re
import stat
import tomllib


VERSION = "0.15.3"
MAX_BYTES = 64 * 1024
KEY = re.compile(r"[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+){0,11}")


def read_toml(workspace, relative):
    target = workspace / relative
    if relative.is_absolute() or target.suffix != ".toml":
        raise ValueError("Expected a TOML path relative to the approved workspace.")
    parent = target.parent.resolve(strict=True)
    if not parent.is_relative_to(workspace):
        raise ValueError("TOML path leaves the approved workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(parent / target.name, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Expected a regular TOML file no larger than 64 KiB.")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("TOML file exceeded 64 KiB while reading it.")
    return data.decode("utf-8")


def typed_model(value):
    if isinstance(value, dict):
        return {key: typed_model(child) for key, child in value.items()}
    if isinstance(value, list):
        return [typed_model(child) for child in value]
    # Compare TOML floats by representation so unchanged NaN values compare equal.
    return type(value), value.hex() if isinstance(value, float) else value


def prepare_expected(original, path, scalar):
    import tomlkit

    model = tomllib.loads(original)
    normalized = deepcopy(model)
    document = tomlkit.parse(original)
    if tomlkit.dumps(document) != original:
        raise ValueError("The baseline does not survive a byte-exact TOML Kit round trip.")
    node, expected_node = document, normalized
    for key in path[:-1]:
        node, expected_node = node[key], expected_node[key]
        if not isinstance(expected_node, dict):
            raise ValueError("Every parent in the selected key path must be a TOML table.")
    key = path[-1]
    if type(expected_node[key]) is not type(scalar):
        raise ValueError("The existing scalar and requested replacement must have the same type.")
    node[key] = scalar
    expected_node[key] = scalar
    expected = tomlkit.dumps(document)
    if typed_model(tomllib.loads(expected)) != typed_model(normalized):
        raise ValueError("The independent TOML parser detected an unexpected semantic change.")
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Authorized synthetic fixture directory")
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--key", required=True, help="Dotted path to an existing unquoted scalar key")
    parser.add_argument("--value-json", required=True, help="New scalar value encoded as JSON")
    args = parser.parse_args()
    try:
        if version("tomlkit") != VERSION:
            raise ValueError(f"Expected TOML Kit {VERSION}.")
        if not KEY.fullmatch(args.key) or len(args.key) > 256 or len(args.value_json.encode("utf-8")) > 1024:
            raise ValueError("Expected a bounded dotted key and a small JSON scalar.")
        value = json.loads(args.value_json)
        if type(value) not in {bool, int, str}:
            raise ValueError("The replacement must be a JSON string, Boolean, or integer.")
        if isinstance(value, str):
            value.encode("utf-8")
        workspace = args.workspace.resolve(strict=True)
        baseline = read_toml(workspace, args.baseline)
        candidate = read_toml(workspace, args.candidate)
        tomllib.loads(candidate)
        expected = prepare_expected(baseline, args.key.split("."), value)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, PackageNotFoundError) as error:
        parser.error(str(error))
    matches = candidate == expected
    print(json.dumps({"version": VERSION, "matched": matches,
                      "candidate_sha256": hashlib.sha256(candidate.encode("utf-8")).hexdigest(),
                      "expected_sha256": hashlib.sha256(expected.encode("utf-8")).hexdigest()}, sort_keys=True))
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main())
