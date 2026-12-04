"""Check observed test case counts in one authorized JUnit XML report."""

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import stat
from xml.etree.ElementTree import ParseError


VERSION = "0.7.1"
BYTE_LIMIT = 256 * 1024


def read_report(workspace, entry):
    path = workspace / entry
    if entry.is_absolute() or entry.suffix != ".xml" or not path.parent.resolve(strict=True).is_relative_to(workspace):
        raise ValueError("Select a relative .xml report inside the authorized workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > BYTE_LIMIT:
            raise ValueError("Expected a regular report within 256 KiB.")
        body = source.read(BYTE_LIMIT + 1)
    if not body or len(body) > BYTE_LIMIT:
        raise ValueError("Expected a nonempty report within 256 KiB.")
    return body


def outcomes(body):
    if version("defusedxml") != VERSION:
        raise ValueError("Use the pinned defusedxml runtime.")
    from defusedxml.ElementTree import fromstring
    from defusedxml.common import DefusedXmlException

    try:
        root = fromstring(body, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ParseError) as error:
        raise ValueError("Invalid JUnit XML or forbidden document features.") from error
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError("Expected the JUnit testsuite or testsuites root.")
    totals = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    result_tags = {"failure": "failed", "error": "errors", "skipped": "skipped"}
    pending = [root]
    while pending:
        suite = pending.pop()
        for node in suite:
            if node.tag in {"testsuite", "testsuites"}:
                pending.append(node)
            elif node.tag == "testcase":
                if suite.tag != "testsuite":
                    raise ValueError("Each test case must be inside a testsuite.")
                recorded = [result_tags[child.tag] for child in node if child.tag in result_tags]
                if len(recorded) > 1:
                    raise ValueError("A test case reports multiple outcomes.")
                totals[recorded[0] if recorded else "passed"] += 1
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--min-cases", required=True, type=int)
    parser.add_argument("--max-failures", type=int, default=0)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.min_cases < 1 or args.max_failures < 0:
        parser.error("Choose a positive test-count minimum and a nonnegative failure budget.")
    try:
        counts = outcomes(read_report(args.workspace.resolve(strict=True), args.report))
    except (OSError, ValueError, RuntimeError, PackageNotFoundError) as error:
        parser.error(str(error))
    executed = counts["passed"] + counts["failed"] + counts["errors"]
    within_budget = executed >= args.min_cases and counts["failed"] + counts["errors"] <= args.max_failures
    print(json.dumps({"status": "passed" if within_budget else "outside-budget", "executed": executed, **counts}))
    return 0 if within_budget else 1


if __name__ == "__main__":
    raise SystemExit(main())
