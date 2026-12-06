"""Test a formatting-preserving TOML edit and detect a lost comment."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/toml-config-preservation/check.py"
BASELINE = '# Build fixture\n[build]\nmode  = "slow" # preserve this\ntimeout = 30\nratio = nan\n'
CANDIDATE = BASELINE.replace('"slow"', '"fast"')


def check(workspace, path="candidate.toml", value='"fast"'):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "baseline.toml", path,
         "--key", "build.mode", "--value-json", value],
        capture_output=True, text=True, check=False, timeout=10,
    )


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-toml-probe-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        baseline = workspace / "baseline.toml"
        baseline.write_text(BASELINE, encoding="utf-8")
        candidate = workspace / "candidate.toml"
        candidate.write_text(CANDIDATE, encoding="utf-8")
        matched = check(workspace)
        if matched.returncode != 0 or json.loads(matched.stdout)["matched"] is not True:
            raise SystemExit(f"Expected the single TOML edit to pass: {matched.stdout}{matched.stderr}")
        candidate.write_text(CANDIDATE.replace(" # preserve this", ""), encoding="utf-8")
        missing_comment = check(workspace)
        if missing_comment.returncode != 1 or json.loads(missing_comment.stdout)["matched"] is not False:
            raise SystemExit(f"A discarded comment went undetected: {missing_comment.stdout}{missing_comment.stderr}")
        candidate.write_text(CANDIDATE.replace("timeout = 30", "timeout = 31"), encoding="utf-8")
        extra_edit = check(workspace)
        if extra_edit.returncode != 1:
            raise SystemExit(f"An unrelated TOML edit went undetected: {extra_edit.stdout}{extra_edit.stderr}")
        candidate.write_text("[build\n", encoding="utf-8")
        invalid = check(workspace)
        if invalid.returncode != 2:
            raise SystemExit(f"Malformed TOML was accepted: {invalid.stdout}{invalid.stderr}")
        candidate.write_text(CANDIDATE, encoding="utf-8")
        invalid_scalar = check(workspace, value='"\\ud800"')
        if invalid_scalar.returncode != 2:
            raise SystemExit(f"An invalid Unicode scalar was accepted: {invalid_scalar.stdout}{invalid_scalar.stderr}")
        outside = check(workspace, "../outside.toml")
        if outside.returncode != 2 or "approved workspace" not in outside.stderr or baseline.read_text() != BASELINE:
            raise SystemExit(f"The checker escaped the input boundary or modified the baseline: {outside.stderr}")
        print(json.dumps({"status": "passed", "one_edit": {"exit": matched.returncode, **json.loads(matched.stdout)},
                          "lost_comment": missing_comment.returncode, "unrelated_edit": extra_edit.returncode,
                          "invalid_syntax": invalid.returncode, "invalid_scalar": invalid_scalar.returncode,
                          "outside_workspace": outside.returncode}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
