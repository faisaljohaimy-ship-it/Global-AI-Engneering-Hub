"""Verify JUnit budgets against synthetic reports in a network-isolated sandbox."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/junit-report-budget/check.py"


def main():
    samples = {
        "within": ('<testsuites><testsuite tests="99"><testcase/><testcase/><testcase><skipped/></testcase></testsuite></testsuites>', 0),
        "failure": ('<testsuite failures="0"><testcase/><testcase><failure/></testcase></testsuite>', 1),
        "skip": ('<testsuite tests="20"><testcase/><testcase><skipped/></testcase></testsuite>', 1),
        "invalid": ('<testsuite><testcase></testsuite>', 2),
        "dtd": ('<!DOCTYPE testsuite><testsuite><testcase/></testsuite>', 2),
    }
    outcomes = {}
    with tempfile.TemporaryDirectory(prefix="f1-junit-report-") as directory:
        root = Path(directory)
        for name, (text, expected) in samples.items():
            entry = f"{name}.xml"
            (root / entry).write_text(text, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(TOOL), "--workspace", directory, "--min-cases", "2", entry],
                capture_output=True, text=True, check=False, timeout=10,
            )
            if result.returncode != expected:
                raise RuntimeError(f"Unexpected {name} exit {result.returncode}: {result.stdout}{result.stderr}")
            outcomes[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}
    if outcomes["within"]["report"] != {"status": "passed", "executed": 2, "passed": 2, "failed": 0, "errors": 0, "skipped": 1}:
        raise RuntimeError("The count did not reflect the test case outcomes.")
    print(json.dumps({"status": "passed", "version": "0.7.1", "cases": outcomes}, indent=2))


if __name__ == "__main__":
    main()
