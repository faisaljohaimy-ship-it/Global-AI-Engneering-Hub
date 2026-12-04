"""Exercise Ruff's static diagnostics and authorized-path boundary."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(binary, tool, workspace, entry, expected_exit, expected_codes=()):
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary),
         "--workspace", str(workspace), "--entry", entry],
        capture_output=True, text=True, timeout=20, check=False,
    )
    result = json.loads(run.stdout)
    codes = tuple(sorted(item["code"] for item in result.get("diagnostics", [])))
    if (run.returncode, codes) != (expected_exit, expected_codes):
        raise RuntimeError(f"{entry} exited {run.returncode}: {run.stdout} {run.stderr}")
    if expected_exit == 2 and "inside the authorized workspace" not in result.get("reason", ""):
        raise RuntimeError(f"expected an authorized-path refusal: {result}")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-python-name-lint-") as folder:
        parent = Path(folder)
        workspace = parent / "project"
        workspace.mkdir()
        clean = workspace / "valid.py"
        broken = workspace / "broken.py"
        outside = parent / "outside.py"
        clean.write_text(
            "import json\nraise AssertionError(json.dumps({'lint_only': True}))\n", encoding="utf-8",
        )
        broken.write_text("import collections\nprint(missing_value)  # noqa: F821\n", encoding="utf-8")
        outside.write_text("print(outside_workspace)\n", encoding="utf-8")
        (workspace / "escape.py").symlink_to(outside)
        before = {path: path.read_bytes() for path in (clean, broken, outside)}
        cases = {
            "valid": verify(binary, tool, workspace, clean.name, 0),
            "findings": verify(binary, tool, workspace, broken.name, 1, ("F401", "F821")),
            "relative-escape": verify(binary, tool, workspace, "../outside.py", 2),
            "symlink-escape": verify(binary, tool, workspace, "escape.py", 2),
        }
        if any(path.read_bytes() != original for path, original in before.items()):
            raise RuntimeError("lint changed a fixture file")
    return {"status": "passed", "cases": cases, "files_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/ruff-python-name-lint/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
