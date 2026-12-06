"""Verify isolated role memberships and deny precedence on synthetic tenants."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/casbin-tenant-decisions/check.py"
    def decision(tenant, expected, subject="sample-reader"):
        return {"subject": subject, "tenant": tenant, "resource": "reports", "action": "read", "expected": expected}

    def rule(tenant, effect):
        return {"role": "reader", "tenant": tenant, "resource": "reports", "action": "read", "effect": effect}

    table = {
        "memberships": [
            {"subject": "sample-reader", "role": "reader", "tenant": "north"},
            {"subject": "sample-reader", "role": "reader", "tenant": "south"},
            {"subject": "reader", "role": "reader", "tenant": "west"},
        ],
        "rules": [rule("north", "allow"), rule("south", "allow"), rule("south", "deny"), rule("west", "allow")],
        "checks": [decision("north", True), decision("south", False), decision("west", False),
                   decision("north", False, "sample-unlisted"),
                   decision("north", False, "reader"), decision("west", True, "reader")],
    }
    with TemporaryDirectory(prefix="gaie-casbin-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        files = {
            "as_expected": ("valid.json", table),
            "relaxed_expected": ("mismatch.json", {**table, "checks": [decision("south", True)]}),
            "unsupported_model": ("unsafe-shape.json", {**table, "model": "arbitrary"}),
            "outside": ("../outside.json", table),
        }
        cases = {}
        for name, (filename, data) in files.items():
            (workspace / filename).write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, filename],
                check=False, text=True, capture_output=True, timeout=8, env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            cases[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

    assert cases["as_expected"]["exit"] == 0, cases
    assert [row["allowed"] for row in cases["as_expected"]["report"]["results"]] == [True, False, False, False, False, True], cases
    assert cases["relaxed_expected"]["exit"] == 1, cases
    assert cases["relaxed_expected"]["report"]["results"] == [{"case": 1, "expected": True, "allowed": False}], cases
    for name in ("unsupported_model", "outside"):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "1.43.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
