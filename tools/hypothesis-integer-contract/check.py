"""Find a counterexample to exact-one integer bucket coverage using Hypothesis."""

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import stat


HYPOTHESIS_VERSION = "6.170.28"
MAX_BYTES = 8 * 1024
MAX_EXAMPLES = 128
MAX_ABS_VALUE = 1_000_000


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON field in contract")
        result[key] = value
    return result


def read_contract(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("contract is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a regular JSON file up to 8 KiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("contract grew past the 8 KiB limit")
    contract = json.loads(content.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(contract, dict) or set(contract) != {"domain", "buckets"}:
        raise ValueError("contract needs domain and buckets")

    def range_ends(value):
        if (not isinstance(value, list) or len(value) != 2
                or any(type(end) is not int or abs(end) > MAX_ABS_VALUE for end in value)
                or value[0] > value[1]):
            raise ValueError("expected an inclusive bounded integer interval")
        return tuple(value)

    first, last = range_ends(contract["domain"])
    buckets = contract["buckets"]
    if not isinstance(buckets, list) or not 1 <= len(buckets) <= 32:
        raise ValueError("expected one to 32 integer buckets")
    intervals = [range_ends(bucket) for bucket in buckets]
    if any(start < first or end > last for start, end in intervals):
        raise ValueError("bucket falls outside the domain")
    return first, last, intervals


def check_coverage(first, last, intervals):
    if version("hypothesis") != HYPOTHESIS_VERSION or version("sortedcontainers") != "2.4.0":
        raise ValueError("expected the reviewed Hypothesis runtime")
    from hypothesis import find, settings, strategies
    from hypothesis.errors import NoSuchExample

    sampled = set()
    initial = None

    def owners(value):
        return sum(start <= value <= end for start, end in intervals)

    def violates(value):
        nonlocal initial
        sampled.add(value)
        failure = owners(value) != 1
        if failure and initial is None:
            initial = value
        return failure

    try:
        counterexample = find(
            strategies.integers(min_value=first, max_value=last),
            violates,
            settings=settings(max_examples=MAX_EXAMPLES, derandomize=True, database=None, deadline=None),
        )
    except NoSuchExample:
        return 0, {"status": "no-counterexample", "sampled": len(sampled)}

    return 1, {
        "status": "counterexample",
        "sampled": len(sampled),
        "initial": initial,
        "counterexample": counterexample,
        "matching_buckets": owners(counterexample),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("contract", type=Path)
    args = parser.parse_args()
    try:
        code, result = check_coverage(*read_contract(args.workspace, args.contract))
    except (OSError, PackageNotFoundError, RecursionError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"version": HYPOTHESIS_VERSION, **result}, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
