"""Measure statement and branch coverage on the fixed synthetic retry rule."""

import argparse
from importlib.metadata import version
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory


VERSION = "7.18.0"
MAX_BYTES = 4 * 1024


def read_cases(workspace, filename):
    workspace = workspace.resolve(strict=True)
    path = (workspace / filename).resolve(strict=True)
    if not path.is_relative_to(workspace):
        raise ValueError("case table is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a regular JSON file up to 4 KiB")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("case table grew beyond 4 KiB")

    codes = json.loads(data)
    if (not isinstance(codes, list) or not 1 <= len(codes) <= 32
            or any(type(code) is not int or not 100 <= code <= 599 for code in codes)):
        raise ValueError("expected one to 32 HTTP status integers from 100 through 599")
    return codes


def measure(codes):
    if version("coverage") != VERSION:
        raise ValueError("expected the reviewed coverage.py runtime")
    from coverage import Coverage
    from coverage.exceptions import CoverageException

    source = Path(__file__).resolve().with_name("retry_fixture.py")
    module_spec = spec_from_file_location("gaie_retry_fixture", source)
    fixture = module_from_spec(module_spec)
    trace = Coverage(data_file=None, config_file=False, branch=True, include=[str(source)])

    try:
        with trace.collect():
            module_spec.loader.exec_module(fixture)
            for code in codes:
                fixture.retry_budget(code)

        with TemporaryDirectory(prefix="gaie-coverage-") as folder:
            report = Path(folder) / "report.json"
            trace.json_report(morfs=[str(source)], outfile=str(report))
            files = json.loads(report.read_text(encoding="utf-8"))["files"]
    except CoverageException as error:
        raise ValueError("could not measure the fixed retry fixture") from error

    if len(files) != 1:
        raise ValueError("coverage report must contain only the fixed fixture")
    summary = next(iter(files.values()))["summary"]
    if summary["num_branches"] != 2:
        raise ValueError("coverage report must contain both outcomes of the retry branch")
    return {
        "version": VERSION,
        "statements": {"covered": summary["covered_lines"], "total": summary["num_statements"]},
        "branches": {"covered": summary["covered_branches"], "total": summary["num_branches"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("case_table", type=Path)
    args = parser.parse_args()
    try:
        report = measure(read_cases(args.workspace, args.case_table))
    except (OSError, ImportError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return int(report["branches"]["covered"] < report["branches"]["total"])


if __name__ == "__main__":
    raise SystemExit(main())
