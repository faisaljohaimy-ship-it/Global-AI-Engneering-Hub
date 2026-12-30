"""Exercise SQLGlot parsing of explicit and implicit join predicates."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


MATCHING = """
WITH active AS (
  SELECT customer.team_id FROM customer JOIN activity ON customer.id = activity.customer_id
)
SELECT * FROM active JOIN teams USING (team_id)
"""
IMPLICIT = """
WITH active AS (
  SELECT customer.team_id FROM customer JOIN activity
)
SELECT * FROM active NATURAL JOIN teams
"""


def verify(wheel, tool, workspace, statement, expected_exit, expected_findings):
    source = workspace / "query.sql"
    source.write_text(statement, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--wheel", str(wheel), "--workspace", str(workspace), "--entry", source.name],
        capture_output=True, text=True, timeout=20, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, result.get("without_on_or_using")) != (expected_exit, expected_findings):
        raise RuntimeError(f"unexpected SQL AST verdict: {run.stdout} {run.stderr}")
    if source.read_text(encoding="utf-8") != statement:
        raise RuntimeError("review mutated the SQL source")
    return {"exit": run.returncode, **result}


def probe(wheel, tool):
    with tempfile.TemporaryDirectory(prefix="f1-sql-join-review-") as folder:
        workspace = Path(folder)
        cases = {
            "both-predicates": verify(wheel, tool, workspace, MATCHING, 0, []),
            "implicit-nested-and-outer": verify(wheel, tool, workspace, IMPLICIT, 1, [1, 2]),
            "multiple-statements-rejected": verify(wheel, tool, workspace, "SELECT 1; SELECT 2", 2, None),
        }
    return {"status": "passed", "cases": cases, "inputs_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/sqlglot-join-review/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.wheel.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
