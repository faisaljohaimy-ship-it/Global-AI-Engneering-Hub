"""Check SPDX license-expression alternatives against an explicit local allowlist."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat


VERSION = "30.4.4"
MAX_BYTES = 16 * 1024


def distinct_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate policy JSON key")
        result[key] = value
    return result


def read_policy(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("policy is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or source.suffix != ".json":
            raise ValueError("expected a regular policy JSON file up to 16 KiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("policy grew beyond 16 KiB")
    policy = json.loads(content.decode("utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(policy, dict) or set(policy) != {"allow", "expressions"}:
        raise ValueError("policy needs only allow and expressions")
    if not isinstance(policy["allow"], list) or len(policy["allow"]) > 64:
        raise ValueError("expected at most 64 allowable license atoms")
    if not isinstance(policy["expressions"], list) or not 1 <= len(policy["expressions"]) <= 32:
        raise ValueError("expected one to 32 SPDX expressions")
    if any(not isinstance(item, str) or len(item) > 256 or not item.isascii() or not item.strip()
           for item in policy["allow"] + policy["expressions"]):
        raise ValueError("expected bounded ASCII SPDX strings")
    return policy


def evaluate(policy):
    if version("license-expression") != VERSION or version("boolean.py") != "5.0":
        raise ValueError("expected the reviewed SPDX parser runtime")
    from license_expression import AND, OR, ExpressionError, LicenseSymbol, LicenseWithExceptionSymbol
    from license_expression import get_spdx_licensing

    parser = get_spdx_licensing()
    try:
        entries = [parser.parse(text, validate=True, strict=True) for text in policy["allow"]]
        expressions = [parser.parse(text, validate=True, strict=True) for text in policy["expressions"]]
    except (ExpressionError, RecursionError) as error:
        raise ValueError("malformed or unknown SPDX expression") from error
    atoms = (LicenseSymbol, LicenseWithExceptionSymbol)
    if not all(isinstance(entry, atoms) for entry in entries):
        raise ValueError("each allowlist entry must be a single license or exact license WITH exception")
    allowed = {str(entry) for entry in entries}

    def permits(node):
        if isinstance(node, AND):
            return all(permits(child) for child in node.args)
        if isinstance(node, OR):
            return any(permits(child) for child in node.args)
        if isinstance(node, atoms):
            return str(node) in allowed
        raise ValueError("unsupported SPDX expression node")

    results = [{"expression": str(node), "allowed": permits(node)} for node in expressions]
    return int(not all(item["allowed"] for item in results)), {"version": VERSION, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("policy", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(read_policy(args.workspace, args.policy))
    except (ImportError, OSError, RecursionError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
