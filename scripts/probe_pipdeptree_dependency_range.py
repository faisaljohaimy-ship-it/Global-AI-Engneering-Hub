"""Replay one compatible and one conflicting synthetic Python dependency."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CHECK = Path(__file__).resolve().parents[1] / "tools/pipdeptree-dependency-range/check.py"


def run(runtime):
    with tempfile.TemporaryDirectory(prefix="f1-pipdeps-fixture-") as directory:
        workspace = Path(directory) / "fixture"
        workspace.mkdir()
        fixture = workspace / "contract.json"
        fixture_data = {"package": "fixture-deploy", "dependency": "fixture-support",
                        "installed": "2.1.0", "minimum": "2.0.0", "before": "3.0.0"}
        cases = (
            ("within_range", {}, "contract.json", 0),
            ("inclusive_minimum", {"installed": "2.0.0"}, "contract.json", 0),
            ("dependency_conflict", {"installed": "1.9.0"}, "contract.json", 1),
            ("upper_limit_excluded", {"installed": "3.0.0"}, "contract.json", 1),
            ("invalid_release", {"installed": "02.1.0"}, "contract.json", 2),
            ("trailing_name_hyphen", {"package": "fixture-deploy-"}, "contract.json", 2),
            ("normalized_name_alias", {"package": "fixture--support"}, "contract.json", 2),
            ("outside_workspace", {}, "../contract.json", 2),
        )
        outcomes = {}
        for key, values, relative, expected in cases:
            contract = {**fixture_data, **values}
            payload = json.dumps(contract)
            fixture.write_text(payload)
            child = subprocess.run(
                [sys.executable, "-I", "-B", str(CHECK), "--workspace", str(workspace),
                 "--runtime", str(runtime), relative], capture_output=True, text=True, timeout=12, check=False,
            )
            assert child.returncode == expected, (key, child.returncode, child.stderr)
            assert fixture.read_text() == payload
            outcomes[key] = {"exit": expected}
            if expected < 2:
                result = json.loads(child.stdout)
                assert result["matched"] == (expected == 0) and result["installed"] == contract["installed"]
                outcomes[key].update(result)
            else:
                assert child.stdout == ""
                outcomes[key]["refused"] = True
        outside = workspace.parent / "outside.json"
        outside.write_text(json.dumps(fixture_data))
        os.link(outside, workspace / "linked.json")
        child = subprocess.run([sys.executable, "-I", "-B", str(CHECK), "--workspace", str(workspace),
                                "--runtime", str(runtime), "linked.json"],
                               capture_output=True, text=True, timeout=12, check=False)
        assert child.returncode == 2 and not child.stdout and "without hard links" in child.stderr
        outcomes["hardlinked_contract"] = {"exit": 2, "refused": True}
        return {"status": "passed", "cases": outcomes, "input_unchanged": True}


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]).resolve(strict=True)), sort_keys=True))
