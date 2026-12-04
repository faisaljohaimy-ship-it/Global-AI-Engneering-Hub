"""Prove that an offline npm inventory detects an omitted or wrong-version dependency."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


EXPECTED = "pkg:npm/gaie-demo-format@1.2.3"


def fixture(workspace, dependency):
    project = {"name": "gaie-demo-app", "version": "1.0.0", "private": True}
    locked = {"name": project["name"], "version": project["version"], "lockfileVersion": 3}
    locked["packages"] = {"": dict(project)}
    if dependency:
        project["dependencies"] = {dependency[0]: dependency[1]}
        locked["packages"][""]["dependencies"] = project["dependencies"]
        locked["packages"]["node_modules/" + dependency[0]] = {"version": dependency[1], "license": "MIT"}
    (workspace / "package.json").write_text(json.dumps(project), encoding="utf-8")
    (workspace / "package-lock.json").write_text(json.dumps(locked), encoding="utf-8")


def main():
    tool, npm = sys.argv[1:]
    runner = Path(__file__).resolve().parents[1] / "tools/cyclonedx-npm-inventory/check.py"
    cases = {}
    with TemporaryDirectory(prefix="f1-cdx-") as directory:
        workspace = Path(directory)
        for name, dependency, expected_exit, expected_count in (
            ("valid", ("gaie-demo-format", "1.2.3"), 0, 1),
            ("omitted", None, 1, 0),
            ("wrong_version", ("gaie-demo-format", "1.2.2"), 1, 1),
        ):
            fixture(workspace, dependency)
            result = subprocess.run(
                [sys.executable, str(runner), "--tool-root", tool, "--npm-cli", npm,
                 "--workspace", directory, "--require-component", EXPECTED],
                check=False, capture_output=True, text=True, timeout=35,
            )
            report = json.loads(result.stdout)
            assert result.returncode == expected_exit, (result.returncode, report, result.stderr)
            assert report["count"] == expected_count, report
            assert report["missing"] == ([EXPECTED] if expected_exit else []), report
            cases[name] = {"exit": result.returncode, **report}
    print(json.dumps({"status": "passed", "fixture": "synthetic package-lock v3", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
