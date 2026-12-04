"""Exercise the esbuild bundle budget against small and enlarged local assets."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-bundle-budget-") as folder:
        workspace = Path(folder)
        (workspace / "main.js").write_text(
            "import { message } from './payload.js';\ndocument.body.textContent = message;\n",
            encoding="utf-8",
        )
        cases = {}
        large = "".join(hashlib.sha256(str(n).encode()).hexdigest() for n in range(16))
        for name, payload, expected in (("small", "hello", 0), ("large", large, 1)):
            (workspace / "payload.js").write_text(
                f"export const message = {json.dumps(payload)};\n", encoding="utf-8",
            )
            run = subprocess.run(
                [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", folder,
                 "--entry", "main.js", "--max-bytes", "384"],
                capture_output=True, text=True, timeout=30, check=False,
            )
            result = json.loads(run.stdout)
            if (run.returncode, result["status"]) != (expected, "passed" if expected == 0 else "over-budget"):
                raise RuntimeError(f"{name} returned {run.returncode}: {run.stdout} {run.stderr}")
            cases[name] = {"exit": run.returncode, **result}
    return {"status": "passed", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/esbuild-bundle-budget/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
