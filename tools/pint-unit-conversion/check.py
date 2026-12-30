"""Check a bounded synthetic unit conversion with the reviewed Pint registry."""

import argparse
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat


PINS = {
    "pint": "0.26.2",
    "flexcache": "0.3",
    "flexparser": "0.4",
    "platformdirs": "4.14.9",
    "typing-extensions": "4.16.0",
}
MAX_FIXTURE = 2048
UNITS = {
    "meter", "centimeter", "kilometer", "second", "millisecond", "gram", "kilogram",
}
INPUT_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,6})?")
EXPECTED_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]{0,10})(?:\.[0-9]{1,11})?")


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("repeated fixture key")
        result[key] = value
    return result


def read_fixture(workspace, path):
    if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
        raise ValueError("expected a relative JSON conversion fixture under the authorized workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for name in path.parts[:-1]:
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, file_flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FIXTURE:
                raise ValueError("expected one regular single-link JSON fixture up to 2048 bytes")
            data = source.read(MAX_FIXTURE + 1)
    finally:
        os.close(directory)
    if len(data) > MAX_FIXTURE:
        raise ValueError("fixture grew beyond 2048 bytes")
    return json.loads(data.decode("utf-8"), object_pairs_hook=distinct_keys)


def decimal_string(value, regexp):
    if not isinstance(value, str) or regexp.fullmatch(value) is None:
        raise ValueError("expected a bounded plain decimal string")
    return Decimal(value)


def validate(fixture):
    if not isinstance(fixture, dict) or set(fixture) != {"value", "from_unit", "to_unit", "expected"}:
        raise ValueError("expected value, from_unit, to_unit and expected")
    source, target = fixture["from_unit"], fixture["to_unit"]
    if any(not isinstance(unit, str) or unit not in UNITS for unit in (source, target)):
        raise ValueError("unit not in the fixed supported set")
    amount = decimal_string(fixture["value"], INPUT_NUMBER)
    expected = fixture["expected"]
    if not isinstance(expected, dict) or set(expected) != {"outcome", "value"}:
        raise ValueError("expected an outcome and value")
    if expected["outcome"] == "converted":
        expected_value = decimal_string(expected["value"], EXPECTED_NUMBER)
    elif expected["outcome"] == "incompatible" and expected["value"] is None:
        expected_value = None
    else:
        raise ValueError("expected a converted decimal value or incompatible with null")
    return source, target, amount, expected["outcome"], expected_value


def evaluate(source, target, amount, expected_outcome, expected_value):
    if any(version(name) != pinned for name, pinned in PINS.items()):
        raise ValueError("expected the reviewed Pint runtime and dependencies")
    from pint import DimensionalityError, UnitRegistry

    with localcontext() as context:
        context.prec = 32
        context.rounding = ROUND_HALF_EVEN
        registry = UnitRegistry(non_int_type=Decimal, cache_folder=None)
        quantity = registry.Quantity(amount, getattr(registry, source))
        try:
            actual = quantity.to(getattr(registry, target)).magnitude
        except DimensionalityError:
            outcome = "incompatible"
            value = None
            actual = None
        else:
            outcome = "converted"
            if not isinstance(actual, Decimal) or not actual.is_finite():
                raise ValueError("reviewed Pint runtime did not return a finite Decimal")
            value = "0" if actual.is_zero() else format(actual.normalize(), "f")
    matched = outcome == expected_outcome and actual == expected_value
    return int(not matched), {
        "status": "matched" if matched else "mismatch",
        "version": PINS["pint"],
        "from_unit": source,
        "to_unit": target,
        "outcome": outcome,
        "value": value,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(*validate(read_fixture(args.workspace, args.fixture)))
    except (ArithmeticError, ImportError, OSError, RecursionError, ValueError):
        parser.exit(2, "Invalid scoped Pint fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
