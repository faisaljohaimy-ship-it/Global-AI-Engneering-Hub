"""Verify inclusive capacity, conflicting constraints and data-only handling."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(binary, tool, workspace, plan, expected, field=None):
    source = workspace / "candidate.json"
    payload = json.dumps(plan)
    source.write_text(payload, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace), "--entry", source.name],
        capture_output=True, text=True, timeout=20, check=False,
    )
    result = json.loads(run.stdout)
    if run.returncode != expected or (field and not any(field in line for line in result.get("diagnostics", []))):
        raise RuntimeError(f"unexpected capacity verdict: {run.stdout} {run.stderr}")
    if source.read_text(encoding="utf-8") != payload:
        raise RuntimeError("capacity check changed the plan")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    plan = {"minReplicas": 2, "maxReplicas": 4, "cpuPerReplicaMcpu": 250, "cpuBudgetMcpu": 1000}
    with tempfile.TemporaryDirectory(prefix="f1-cue-capacity-") as folder:
        workspace = Path(folder)
        cases = {
            "budget-equality": verify(binary, tool, workspace, plan, 0),
            "aggregate-budget-drift": verify(binary, tool, workspace, {**plan, "cpuBudgetMcpu": 999}, 1, "cpuBudgetMcpu"),
            "inverted-replica-bounds": verify(binary, tool, workspace, {**plan, "minReplicas": 5}, 1, "maxReplicas"),
            "unknown-directive-is-data": verify(binary, tool, workspace, {**plan, "cueRegistry": "none"}, 1, "cueRegistry"),
        }
    return {"status": "passed", "cases": cases, "inputs_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/cue-capacity-contract/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
