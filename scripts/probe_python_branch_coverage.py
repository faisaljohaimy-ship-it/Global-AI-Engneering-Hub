"""Exercise measured branch coverage on the static retry budget fixture."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    adapter = Path(__file__).resolve().parent.parent / "tools/python-branch-coverage/check.py"
    with TemporaryDirectory(prefix="gaie-branch-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        (workspace / ".coveragerc").write_text("[run]\nbranch = False\n", encoding="utf-8")
        cases = {
            "full": ("full.json", [503, 200]),
            "partial": ("partial.json", [503]),
            "invalid": ("invalid.json", [False]),
            "outside": ("../outside.json", [503, 200]),
        }
        proof = {}
        for name, (filename, data) in cases.items():
            (workspace / filename).write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", adapter, workspace, filename],
                cwd=workspace, env={"HOME": folder, "LANG": "C.UTF-8"},
                text=True, capture_output=True, check=False, timeout=8,
            )
            proof[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

    assert proof["full"]["exit"] == 0 and proof["partial"]["exit"] == 1, proof
    assert proof["full"]["report"]["statements"] == proof["partial"]["report"]["statements"], proof
    statements = proof["partial"]["report"]["statements"]
    assert statements["total"] > 0 and statements["covered"] == statements["total"], proof
    assert proof["full"]["report"]["branches"] == {"covered": 2, "total": 2}, proof
    assert proof["partial"]["report"]["branches"] == {"covered": 1, "total": 2}, proof
    assert proof["invalid"] == proof["outside"] == {"exit": 2, "report": None}, proof
    print(json.dumps({"status": "passed", "version": "7.18.0", "cases": proof}, indent=2))


if __name__ == "__main__":
    main()
