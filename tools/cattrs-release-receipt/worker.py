"""Convert a fixed, synthetic receipt structure using the approved pure-Python wheels."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from typing import Literal


WHEEL_NAMES = ("cattrs-26.2.1-py3-none-any.whl", "attrs-26.1.0-py3-none-any.whl",
               "typing_extensions-4.16.0-py3-none-any.whl")


@dataclass(frozen=True)
class Check:
    name: str
    status: Literal["passed", "failed", "pending"]
    attempts: int


@dataclass(frozen=True)
class Release:
    version: int
    sha: str
    checks: tuple[Check, ...]


def unique_mapping(rows):
    result = dict(rows)
    if len(result) != len(rows):
        raise ValueError("Duplicate JSON field")
    return result


def invalid_constant(_):
    raise ValueError("Invalid JSON constant")


def decimal(value, _):
    if type(value) is int and 0 <= value <= 9999:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,4}", value):
        return int(value)
    raise ValueError("Invalid number")


def text(value, _):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("Invalid text")
    return value


def validate(document, converter):
    if not isinstance(document, dict) or not isinstance(document.get("checks"), list):
        raise ValueError("Invalid receipt shape")
    if not 1 <= len(document["checks"]) <= 24:
        raise ValueError("Invalid check count")
    receipt = converter.structure(document, Release)
    if receipt.version < 1 or not re.fullmatch(r"[0-9a-f]{40}", receipt.sha):
        raise ValueError("Invalid release identity")
    if len({item.name for item in receipt.checks}) != len(receipt.checks):
        raise ValueError("Duplicate check name")
    if any(not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", item.name) or item.attempts > 99 for item in receipt.checks):
        raise ValueError("Invalid check data")
    normalized = converter.unstructure(receipt)
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
    return {
        "status": "valid", "checks": len(receipt.checks),
        "passes": sum(item.status == "passed" for item in receipt.checks),
        "normalized_sha256": sha256(canonical).hexdigest(),
    }


def main():
    sys.path[:0] = [str(Path.cwd() / name) for name in WHEEL_NAMES]
    from cattrs import Converter
    from cattrs.errors import BaseValidationError

    converter = Converter(forbid_extra_keys=True)
    converter.register_structure_hook(int, decimal)
    converter.register_structure_hook(str, text)
    try:
        data = json.loads(Path("receipt.json").read_text(encoding="utf-8"),
                          object_pairs_hook=unique_mapping, parse_constant=invalid_constant)
        verdict = validate(data, converter)
    except (ValueError, TypeError, RecursionError, BaseValidationError):
        print(json.dumps({"status": "invalid"}))
        return 1
    print(json.dumps(verdict, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
