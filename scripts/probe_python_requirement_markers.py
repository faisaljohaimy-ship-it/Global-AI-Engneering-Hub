"""Verify explicit cross-platform requirement-marker choices and refuse extrapolation."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/python-requirement-markers/check.py"


def environment(system, os_name, sys_platform, python):
    return {
        "implementation_name": "cpython", "implementation_version": python,
        "os_name": os_name, "platform_machine": "x86_64", "platform_python_implementation": "CPython",
        "platform_release": "fixture", "platform_system": system, "platform_version": "fixture",
        "python_full_version": python, "python_version": python.rsplit(".", 1)[0],
        "sys_platform": sys_platform, "extra": "",
    }


def check(workspace, path="targets.json"):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), path],
        capture_output=True, text=True, check=False, timeout=10,
    )


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-python-markers-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        path = workspace / "targets.json"
        fixture = {
            "requirements": [
                "Fixture_Core==1.0",
                'fixture-compat==2.0.1; python_version < "3.13"',
                'fixture-os==3.0; sys_platform == "linux"',
                'fixture-os==4.0; sys_platform == "win32"',
            ],
            "targets": {
                "linux": {"environment": environment("Linux", "posix", "linux", "3.12.14"),
                          "expected": {"fixture-core": "1.0.0", "fixture-compat": "2.0.1", "fixture-os": "3.0"}},
                "windows": {"environment": environment("Windows", "nt", "win32", "3.13.9"),
                            "expected": {"fixture-core": "1.0", "fixture-os": "4.0"}},
            },
        }
        path.write_text(json.dumps(fixture), encoding="utf-8")
        positive = check(workspace)
        if positive.returncode != 0:
            raise SystemExit(f"Approved targets did not match their pins: {positive.stdout}{positive.stderr}")
        reports = json.loads(positive.stdout)["targets"]
        if reports["linux"]["selected"].get("fixture-compat") != "2.0.1" or "fixture-compat" in reports["windows"]["selected"]:
            raise SystemExit(f"Python marker did not use the two explicit versions: {reports}")
        fixture["targets"]["windows"]["expected"]["fixture-os"] = "3.0"
        path.write_text(json.dumps(fixture), encoding="utf-8")
        wrong_pin = check(workspace)
        if wrong_pin.returncode != 1 or json.loads(wrong_pin.stdout)["targets"]["windows"]["matches"]:
            raise SystemExit(f"An incorrect Windows pin went undetected: {wrong_pin.stdout}{wrong_pin.stderr}")
        fixture["targets"]["windows"]["environment"].pop("sys_platform")
        path.write_text(json.dumps(fixture), encoding="utf-8")
        incomplete = check(workspace)
        if incomplete.returncode != 2 or "explicitly" not in incomplete.stderr:
            raise SystemExit(f"An incomplete target picked up the host platform: {incomplete.stdout}{incomplete.stderr}")
        fixture["requirements"][0] = "fixture-core @ https://example.invalid/sample.whl"
        path.write_text(json.dumps(fixture), encoding="utf-8")
        url = check(workspace)
        if url.returncode != 2 or "without URL" not in url.stderr:
            raise SystemExit(f"The tool accepted an out-of-scope requirement URL: {url.stdout}{url.stderr}")
        outside = check(workspace, "../out-of-scope.json")
        if outside.returncode != 2 or "approved workspace" not in outside.stderr:
            raise SystemExit(f"The filesystem scope was not enforced: {outside.stdout}{outside.stderr}")
        print(json.dumps({"status": "passed", "targets": reports, "matched_exit": positive.returncode,
                          "wrong_pin": wrong_pin.returncode, "incomplete_target": incomplete.returncode,
                          "requirement_url": url.returncode, "outside_workspace": outside.returncode}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
