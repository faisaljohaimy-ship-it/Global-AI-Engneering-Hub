"""Replay native Polars one-to-many acceptance and uniqueness failures offline."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/polars-join-cardinality/check.py"
    with TemporaryDirectory(prefix="gaie-polars-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        fixtures = {
            "one_to_many": ("valid.json", {"left": [10, 20], "right": [10, 10, 20]}),
            "duplicate_left": ("duplicates.json", {"left": [10, 10, 20], "right": [10, 10, 20]}),
            "unmatched_duplicate_left": ("unmatched-duplicates.json", {"left": [10, 20, 20], "right": [10, 10]}),
            "invalid_key": ("invalid.json", {"left": [True], "right": [1]}),
            "outside": ("../outside.json", {"left": [10], "right": [10]}),
        }
        cases = {}
        for name, (filename, fixture) in fixtures.items():
            (workspace / filename).write_text(json.dumps(fixture), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, filename],
                text=True, capture_output=True, check=False, timeout=8,
                env={"HOME": folder, "LANG": "C.UTF-8", "POLARS_MAX_THREADS": "1"},
            )
            cases[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

    assert cases["one_to_many"] == {
        "exit": 0, "report": {"version": "2.2.0", "cardinality": "1:m", "status": "passed",
                              "left_rows": 2, "right_rows": 3, "joined_rows": 3},
    }, cases
    for name in ("duplicate_left", "unmatched_duplicate_left"):
        assert cases[name]["exit"] == 1, cases
        assert cases[name]["report"]["status"] == "cardinality-mismatch", cases
        assert cases[name]["report"]["joined_rows"] is None, cases
    assert cases["invalid_key"] == cases["outside"] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "2.2.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
