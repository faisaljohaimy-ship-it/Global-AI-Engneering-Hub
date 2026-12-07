"""Prove offline Prometheus rule checking on synthetic local data."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TOOL = Path(__file__).resolve().parents[1] / "tools/promtool-rule-validation/check.py"
RULES = """groups:
  - name: synthetic-health
    rules:
      - alert: FixtureTargetDown
        expr: up == 0
        for: 2m
        labels:
          severity: test
      - record: fixture:target_up
        expr: max(up)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("promtool", type=Path)
    binary = parser.parse_args().promtool.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-promtool-proof-") as folder:
        root = Path(folder)
        workspace = root / "selected"
        workspace.mkdir()
        (workspace / "healthy.yml").write_text(RULES, encoding="utf-8")
        (workspace / "bad-promql.yml").write_text(RULES.replace("up == 0", "sum("), encoding="utf-8")
        (workspace / "bad-field.yml").write_text(RULES.replace("for: 2m", "unknown_field: 2m"), encoding="utf-8")
        (workspace / "oversize.yml").write_bytes(b" " * (128 * 1024 + 1))
        outside = root / "outside.yml"
        outside.write_text(RULES, encoding="utf-8")
        (workspace / "linked.yml").symlink_to(outside)
        wrong = root / "wrong-executable"
        wrong.write_bytes(b"synthetic unreviewed tool")
        original = {path.name: path.read_bytes() for path in workspace.iterdir() if not path.is_symlink()}

        def run(file, executable=binary):
            result = subprocess.run(
                [sys.executable, "-I", "-B", TOOL, "--workspace", workspace, "--promtool", executable, file],
                cwd=workspace, env={"PATH": "/usr/bin:/bin", "HOME": folder, "LANG": "C.UTF-8"},
                capture_output=True, check=False, text=True, timeout=25,
            )
            assert not result.stderr and "FixtureTargetDown" not in result.stdout and folder not in result.stdout
            return {"exit": result.returncode, **json.loads(result.stdout)}

        cases = {
            "healthy": run("healthy.yml"),
            "invalid-promql": run("bad-promql.yml"),
            "invalid-rule-yaml": run("bad-field.yml"),
            "oversize": run("oversize.yml"),
            "outside": run("../outside.yml"),
            "symlink": run("linked.yml"),
            "wrong-executable": run("healthy.yml", wrong),
        }
        unchanged = original == {p.name: p.read_bytes() for p in workspace.iterdir() if not p.is_symlink()}
        unchanged = unchanged and (workspace / "linked.yml").readlink() == outside
    assert unchanged
    assert cases["healthy"] == {"exit": 0, "status": "passed", "version": "3.16.0", "rules": 2}, cases
    assert cases["invalid-promql"] == {"exit": 1, "status": "invalid", "version": "3.16.0",
                                       "diagnostic": "promql-syntax", "rule_line": 5}, cases
    assert cases["invalid-rule-yaml"] == {"exit": 1, "status": "invalid", "version": "3.16.0",
                                          "diagnostic": "rule-yaml", "rule_line": 6}, cases
    for name in ("oversize", "outside", "symlink", "wrong-executable"):
        assert cases[name]["exit"] == 2 and cases[name]["status"] == "refused", cases
    print(json.dumps({"status": "passed", "input_unchanged": unchanged, "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
