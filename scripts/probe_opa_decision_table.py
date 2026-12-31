"""Exercise the fixed OPA decision tests on an isolated synthetic role/action table."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/opa-decision-table/check.py"


def run(workspace, binary, filename="decisions.json"):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--opa", str(binary), "--workspace", str(workspace), filename],
        capture_output=True, text=True, timeout=25, check=False,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-opa-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        fixture = workspace / "decisions.json"
        matrix = {
            "allowed_roles": {"preview": ["quality"]},
            "cases": [
                {"label": "quality-preview-allow", "role": "quality", "action": "preview", "allow": True},
                {"label": "guest-preview-deny", "role": "guest", "action": "preview", "allow": False},
                {"label": "unknown-action-deny", "role": "quality", "action": "unknown", "allow": False},
            ],
        }
        fixture.write_text(json.dumps(matrix), encoding="utf-8")
        positive = run(workspace, args.binary)
        if positive.returncode != 0 or json.loads(positive.stdout) != {"version": "1.23.0", "evaluated": 3, "failed": []}:
            raise SystemExit(f"The authorized matrix did not satisfy every expectation: {positive.stdout}{positive.stderr}")
        matrix["allowed_roles"]["preview"].append("guest")
        fixture.write_text(json.dumps(matrix), encoding="utf-8")
        mismatch = run(workspace, args.binary)
        if mismatch.returncode != 1 or json.loads(mismatch.stdout)["failed"] != ["guest-preview-deny"]:
            raise SystemExit(f"The fixture failed to reject an unexpected allow: {mismatch.stdout}{mismatch.stderr}")
        denied = run(workspace, args.binary, "../out-of-scope.json")
        if denied.returncode != 2 or "approved workspace" not in denied.stderr:
            raise SystemExit(f"A fixture path escaped the authorized root: {denied.stdout}{denied.stderr}")
        fake = workspace / "unsigned-opa"
        fake.write_text("unexpected binary bytes", encoding="utf-8")
        wrong_binary = run(workspace, fake)
        if wrong_binary.returncode != 2 or "reviewed asset" not in wrong_binary.stderr:
            raise SystemExit(f"An unpinned executable was accepted: {wrong_binary.stdout}{wrong_binary.stderr}")
        fixture.write_text("[" * 1400 + "0" + "]" * 1400, encoding="utf-8")
        nested = run(workspace, args.binary)
        if nested.returncode != 2 or nested.stdout:
            raise SystemExit(f"A nested invalid table was accepted: {nested.stdout}{nested.stderr}")
        print(json.dumps({"status": "passed", "matched": {"exit": positive.returncode, **json.loads(positive.stdout)},
                          "unexpected_allow": {"exit": mismatch.returncode, **json.loads(mismatch.stdout)},
                          "outside_workspace_rejected": denied.returncode,
                          "unpinned_binary_rejected": wrong_binary.returncode,
                          "nested_invalid_table_rejected": nested.returncode}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
