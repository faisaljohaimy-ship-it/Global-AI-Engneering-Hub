"""Exercise the local Griffe wrapper on unchanged, broken, and malformed public modules."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/griffe-api-compatibility/check.py"
CANARY = "raise RuntimeError('static fixture must not execute')\n"


def run(workspace):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "old/feature.py", "new/feature.py"],
        check=False, capture_output=True, text=True, timeout=15,
    )


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-api-probe-") as directory:
        workspace = Path(directory)
        baseline = workspace / "old/feature.py"
        candidate = workspace / "new/feature.py"
        baseline.parent.mkdir()
        candidate.parent.mkdir()
        baseline.write_text(CANARY + "def read(path, mode='r'): return path\ndef save(value): return value\n")
        candidate.write_text(baseline.read_text() + "def describe(path): return path\n")
        compatible = run(workspace)
        if compatible.returncode != 0 or json.loads(compatible.stdout)["breakages"]:
            raise SystemExit(f"Compatible API rejected: {compatible.stdout}{compatible.stderr}")

        candidate.write_text(CANARY + "def read(path): return path\n")
        breaking = run(workspace)
        if breaking.returncode != 1:
            raise SystemExit(f"Breaking API not detected: {breaking.stdout}{breaking.stderr}")
        findings = json.loads(breaking.stdout)["breakages"]
        expected = {("feature.read", "PARAMETER_REMOVED"), ("feature.save", "OBJECT_REMOVED")}
        if {(finding["object"], finding["kind"]) for finding in findings} != expected:
            raise SystemExit(f"Unexpected reported API breaks: {findings}")

        candidate.write_text("def invalid(\n")
        malformed = run(workspace)
        if malformed.returncode != 2:
            raise SystemExit(f"Malformed scope accepted: {malformed.stdout}{malformed.stderr}")
        print(json.dumps({"status": "passed", "additive_change": compatible.returncode,
                          "breaking_change": breaking.returncode, "findings": findings,
                          "malformed_source_rejected": malformed.returncode, "target_execution": False},
                         sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
