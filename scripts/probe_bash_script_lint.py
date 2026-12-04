"""Exercise a Bash quoting mistake and its repair without executing either script."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-bash-lint-") as folder:
        workspace = Path(folder)
        script = workspace / "example.sh"
        cases = {}
        for name, expected, expansion in (("unquoted", 1, "$name"), ("quoted", 0, '"$name"')):
            script.write_text(f"#!/bin/bash\nname='two words'\nprintf '%s\\n' {expansion}\n", encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", folder,
                 "--entry", script.name], capture_output=True, text=True, timeout=25, check=False,
            )
            result = json.loads(run.stdout)
            codes = [comment["code"] for comment in result["comments"]]
            if (run.returncode, codes) != (expected, [2086] if expected else []):
                raise RuntimeError(f"{name} returned {run.returncode}: {run.stdout} {run.stderr}")
            cases[name] = {"exit": run.returncode, "status": result["status"], "diagnostic_codes": codes}
    return {"status": "passed", "version": result["version"], "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/shellcheck-bash-lint/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
