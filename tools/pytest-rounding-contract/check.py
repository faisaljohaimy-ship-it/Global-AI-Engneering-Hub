"""Run an offline pytest suite over a bounded JSON decimal rounding table."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree


PINS = {"pytest": "9.2.0", "iniconfig": "2.3.1", "packaging": "26.4", "pluggy": "1.7.0", "pygments": "2.21.0"}
MODE = {"half-even", "half-up"}
DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,6})?")
CENTS = re.compile(r"-?(?:0|[1-9][0-9]{0,6})\.[0-9]{2}")
MAX_BYTES = 8 * 1024


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate keys are not allowed in the case table")
        result[name] = value
    return result


def read_cases(workspace, filename):
    workspace = workspace.resolve(strict=True)
    path = (workspace / filename).resolve(strict=True)
    if not path.is_relative_to(workspace):
        raise ValueError("case table is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a regular JSON file up to 8 KiB")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("case table grew beyond 8 KiB")

    cases = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(cases, list) or not 1 <= len(cases) <= 32:
        raise ValueError("expected one to 32 rounding cases")
    for case in cases:
        if (not isinstance(case, dict) or set(case) != {"input", "mode", "expected"}
                or any(not isinstance(value, str) for value in case.values())
                or not DECIMAL.fullmatch(case["input"]) or case["mode"] not in MODE
                or not CENTS.fullmatch(case["expected"])):
            raise ValueError("expected bounded decimal strings and a supported rounding mode")
    return cases


def run_cases(cases):
    if any(version(package) != pin for package, pin in PINS.items()):
        raise ValueError("expected the reviewed pytest runtime")
    fixture = Path(__file__).resolve().with_name("rounding_fixture.py")
    with TemporaryDirectory(prefix="gaie-pytest-rounding-") as folder:
        root = Path(folder)
        (root / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
        (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (root / "rounding_fixture.py").write_bytes(fixture.read_bytes())
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "pytest", "-c", "pytest.ini", "--noconftest",
             "--disable-plugin-autoload", "-p", "no:cacheprovider", "-q", "--tb=no",
             "--junitxml=report.xml", "rounding_fixture.py"],
            cwd=root, env={"HOME": folder, "LANG": "C.UTF-8"},
            capture_output=True, timeout=8, check=False,
        )
        if result.returncode not in (0, 1):
            raise ValueError("pytest could not run the reviewed fixture")
        rows = ElementTree.parse(root / "report.xml").findall(".//testcase")
        if len(rows) != len(cases) or any(row.find("error") is not None or row.find("skipped") is not None for row in rows):
            raise ValueError("pytest report is incomplete")
        failed = [row.attrib["name"] for row in rows if row.find("failure") is not None]
        if bool(failed) != bool(result.returncode):
            raise ValueError("pytest result and report disagree")
        return result.returncode, {"version": PINS["pytest"], "cases": len(rows), "failed": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("case_table", type=Path)
    args = parser.parse_args()
    try:
        exit_code, report = run_cases(read_cases(args.workspace, args.case_table))
    except (OSError, ImportError, ValueError, ElementTree.ParseError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
