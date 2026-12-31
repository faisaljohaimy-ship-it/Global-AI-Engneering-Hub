"""Run a deterministic synthetic pass, shrink and scope test against the reviewed runtime."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/hypothesis-integer-contract/check.py"
    with TemporaryDirectory(prefix="f1-hypothesis-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        complete = {"domain": [-50, 512], "buckets": [[-50, 10], [11, 255], [256, 512]]}
        gap = {"domain": [-50, 512], "buckets": [[-50, 10], [256, 512]]}
        for name, data in (
            ("complete.json", complete), ("gap.json", gap),
            ("malformed.json", {"domain": [False, 4], "buckets": [[0, 4]]}),
            ("../outside.json", complete),
        ):
            (workspace / name).write_text(json.dumps(data), encoding="utf-8")
        (workspace / "duplicate.json").write_text('{"domain":[0,4],"domain":[1,4],"buckets":[[1,4]]}', encoding="utf-8")
        (workspace / "nested.json").write_text("[" * 1400 + "0" + "]" * 1400, encoding="utf-8")

        def run(name):
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, name],
                text=True, capture_output=True, check=False, timeout=8,
                env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            return {"exit": result.returncode, "result": json.loads(result.stdout) if result.stdout else None}

        cases = {
            "complete": run("complete.json"),
            "gap": run("gap.json"),
            "gap_replay": run("gap.json"),
            "malformed": run("malformed.json"),
            "outside": run("../outside.json"),
            "duplicate": run("duplicate.json"),
            "nested": run("nested.json"),
        }

    assert cases["complete"]["exit"] == 0 and cases["complete"]["result"]["sampled"] > 0, cases
    assert cases["gap"]["exit"] == 1 and cases["gap"] == cases["gap_replay"], cases
    found = cases["gap"]["result"]
    assert found["counterexample"] == 11 and found["matching_buckets"] == 0, cases
    assert found["initial"] > found["counterexample"], cases
    for name in ("malformed", "outside", "duplicate", "nested"):
        assert cases[name] == {"exit": 2, "result": None}, cases
    print(json.dumps({"status": "passed", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
