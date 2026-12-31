"""Prove Ninja target inspection reports drift without invoking build recipes."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


VALID = """rule forbidden_recipe
  command = deliberately-missing-f1-command

build build.ninja: forbidden_recipe
build bundle: forbidden_recipe
build report$ space: phony bundle
"""
EXPECTED = ["build.ninja", "bundle", "report space"]


def verify(binary, tool, workspace, contents, code):
    source = workspace / "build.ninja"
    source.write_text(contents, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace),
         "--manifest", source.name, "--expected", "targets.json"],
        capture_output=True, text=True, timeout=17, check=False,
    )
    result = json.loads(run.stdout)
    if run.returncode != code:
        raise RuntimeError(f"unexpected Ninja target verdict: {run.stdout} {run.stderr}")
    if source.read_text(encoding="utf-8") != contents:
        raise RuntimeError("Ninja modified the manifest")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-ninja-inventory-") as folder:
        workspace = Path(folder)
        (workspace / "targets.json").write_text(json.dumps(EXPECTED), encoding="utf-8")
        cases = {
            "exact-targets": verify(binary, tool, workspace, VALID, 0),
            "target-drift": verify(binary, tool, workspace, VALID.replace("report$ space", "debug-export"), 1),
            "external-manifest-refused": verify(binary, tool, workspace, VALID + "\nsubninja $\n  hidden.ninja\n", 2),
        }
        cases["nul-byte-refused"] = verify(binary, tool, workspace, VALID + "\0", 2)
        if "must not contain NUL" not in cases["nul-byte-refused"].get("reason", ""):
            raise RuntimeError("NUL input was not rejected during preflight")
        if cases["exact-targets"]["targets"] != EXPECTED:
            raise RuntimeError("unexpected exact target names")
        if (cases["target-drift"]["missing"], cases["target-drift"]["unexpected"]) != (["report space"], ["debug-export"]):
            raise RuntimeError("unexpected target drift categories")
        if "standalone manifests" not in cases["external-manifest-refused"].get("reason", ""):
            raise RuntimeError("external manifest loads were not rejected before Ninja")
    return {"status": "passed", "cases": cases, "input_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/ninja-target-inventory/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
