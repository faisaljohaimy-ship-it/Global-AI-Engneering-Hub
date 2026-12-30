"""Prove ignore, negation, anchoring, and genuine mismatched expectations."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CONTRACT = {
    "patterns": ["build/*", "!build/keep.txt", "/scratch/", "*.tmp"],
    "expectations": [
        {"path": "build/output.log", "ignored": True},
        {"path": "build/keep.txt", "ignored": False},
        {"path": "scratch/trial.json", "ignored": True},
        {"path": "docs/scratch/trial.json", "ignored": False},
        {"path": "docs/مسودة.tmp", "ignored": True},
    ],
}


def main():
    wheel = Path(sys.argv[1])
    tool = Path(__file__).resolve().parents[1] / "tools/pathspec-gitignore-contract/check.py"
    with TemporaryDirectory(prefix="f1-pathspec-check-") as folder:
        workspace = Path(folder)

        def run(document, artifact=wheel):
            data = document if isinstance(document, str) else json.dumps(document, ensure_ascii=False)
            (workspace / "fixture.json").write_text(data, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(tool), "--wheel", str(artifact), "--workspace", folder,
                 "--contract", "fixture.json"],
                capture_output=True, text=True, check=False, timeout=15,
            )
            return result.returncode, json.loads(result.stdout)

        code, actual = run(CONTRACT)
        assert code == 0 and actual["observed"] == CONTRACT["expectations"], actual
        accepted = {"exit": code, **actual}

        wrong = deepcopy(CONTRACT)
        wrong["expectations"][1]["ignored"] = True
        code, actual = run(wrong)
        assert code == 1 and actual["mismatches"] == [
            {"path": "build/keep.txt", "ignored": False, "expected_ignored": True}
        ], actual
        mismatched = {"exit": code, **actual}

        wrong["expectations"][1]["path"] = "../out.txt"
        code, actual = run(wrong)
        assert code == 2 and actual["reason"] == "expected canonical relative POSIX path strings", actual
        traversal = {"exit": code, **actual}

        duplicate_case = '{"patterns":["*.tmp"],"expectations":[{"path":"a.tmp","ignored":true,"ignored":false}]}'
        code, actual = run(duplicate_case)
        assert code == 2 and actual["reason"] == "duplicate JSON object key", actual
        duplicate = {"exit": code, **actual}

        altered = workspace / "altered.whl"
        artifact = bytearray(wheel.read_bytes())
        artifact[0] ^= 1
        altered.write_bytes(artifact)
        code, actual = run(CONTRACT, altered)
        assert code == 2 and actual["reason"] == "PathSpec wheel does not match the reviewed bytes", actual
        tamper = {"exit": code, **actual}

    print(json.dumps({
        "status": "passed", "fixture": "synthetic path strings; no repository or Git worktree",
        "accepted": accepted, "wrong_expectation": mismatched, "traversal": traversal,
        "duplicate_expected_value": duplicate, "tampered_wheel": tamper,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
