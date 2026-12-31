"""Verify exact Go module pins and local-replacement detection with real Go."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


VALID = "module example.invalid/f1\n\ngo 1.27.4\ntoolchain go1.27.4\n"


def verify(binary, tool, workspace, text, code, expected_go, expected_local):
    source = workspace / "go.mod"
    source.write_text(text, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace),
         "--entry", source.name, "--target", "1.27.4"],
        capture_output=True, text=True, timeout=18, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, result.get("go"), result.get("local_replacements")) != (code, expected_go, expected_local):
        raise RuntimeError(f"unexpected Go module verdict: {run.stdout} {run.stderr}")
    if source.read_text(encoding="utf-8") != text:
        raise RuntimeError("Go module inspection changed the file")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-go-mod-") as folder:
        workspace = Path(folder)
        cases = {
            "exact-pins": verify(binary, tool, workspace, VALID, 0, "1.27.4", 0),
            "go-version-drift": verify(binary, tool, workspace, VALID.replace("go 1.27.4", "go 1.27.3"), 1, "1.27.3", 0),
            "local-path-replace": verify(binary, tool, workspace, VALID + "\nreplace example.invalid/dep => ../private\n", 1, "1.27.4", 1),
        }
    return {"status": "passed", "cases": cases, "input_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/go-module-toolchain/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
