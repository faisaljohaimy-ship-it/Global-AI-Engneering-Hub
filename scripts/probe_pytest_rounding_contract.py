"""Replay passing and failing pytest decimal contracts in a disposable workspace."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/pytest-rounding-contract/check.py"
    cases = [
        {"input": "2.345", "mode": "half-even", "expected": "2.34"},
        {"input": "2.345", "mode": "half-up", "expected": "2.35"},
        {"input": "-2.345", "mode": "half-up", "expected": "-2.35"},
    ]
    with TemporaryDirectory(prefix="gaie-pytest-probe-") as temp:
        workspace = Path(temp) / "workspace"
        workspace.mkdir()
        (workspace / "conftest.py").write_text("raise RuntimeError('project conftest must not run')\n", encoding="utf-8")
        fixtures = {
            "passing.json": cases,
            "failing.json": [cases[0], {**cases[1], "expected": "2.34"}, cases[2]],
            "invalid.json": [{**cases[0], "mode": "unknown"}],
            "../outside.json": cases,
        }
        for filename, data in fixtures.items():
            (workspace / filename).write_text(json.dumps(data), encoding="utf-8")

        def run(filename):
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, filename],
                capture_output=True, check=False, text=True, timeout=10,
                env={"HOME": temp, "LANG": "C.UTF-8", "PYTEST_ADDOPTS": "--nonexistent-project-option"},
            )
            return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

        proof = {case: run(filename) for case, filename in zip(
            ("passing", "failing", "invalid", "outside"), fixtures
        )}
        (workspace / "duplicate.json").write_text(
            '[{"input":"2.345","mode":"half-up","expected":"2.34","expected":"2.35"}]',
            encoding="utf-8",
        )
        proof["duplicate_key"] = run("duplicate.json")

    assert proof["passing"] == {"exit": 0, "report": {"version": "9.2.0", "cases": 3, "failed": []}}, proof
    assert proof["failing"] == {
        "exit": 1, "report": {"version": "9.2.0", "cases": 3, "failed": ["test_rounding[case-2]"]},
    }, proof
    assert proof["invalid"] == proof["outside"] == {"exit": 2, "report": None}, proof
    assert proof["duplicate_key"] == {"exit": 2, "report": None}, proof
    print(json.dumps({"status": "passed", "version": "9.2.0", "cases": proof}, indent=2))


if __name__ == "__main__":
    main()
