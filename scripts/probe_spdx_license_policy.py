"""Exercise SPDX choices, requirements, exceptions and malformed inputs offline."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/spdx-license-policy/check.py"
    with TemporaryDirectory(prefix="gaie-spdx-policy-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        files = {
            "alternative_allowed": ("alternative.json", ["MIT", "Apache-2.0"], ["(MIT AND GPL-2.0-only) OR Apache-2.0"]),
            "conjunction_denied": ("required.json", ["MIT"], ["MIT AND GPL-2.0-only"]),
            "exception_denied": ("exception-denied.json", ["Apache-2.0"], ["Apache-2.0 WITH LLVM-exception"]),
            "exception_allowed": ("exception-allowed.json", ["Apache-2.0 WITH LLVM-exception"], ["Apache-2.0 WITH LLVM-exception"]),
            "invalid_symbol": ("unknown.json", ["MIT"], ["MIT OR Not-A-License"]),
            "composite_policy_entry": ("invalid-entry.json", ["MIT OR Apache-2.0"], ["MIT"]),
            "outside": ("../outside.json", ["MIT"], ["MIT"]),
        }
        cases = {}
        for name, (filename, allowed, expressions) in files.items():
            (workspace / filename).write_text(json.dumps({"allow": allowed, "expressions": expressions}), encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, filename],
                text=True, capture_output=True, check=False, timeout=8, env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            cases[name] = {"exit": run.returncode, "report": json.loads(run.stdout) if run.stdout else None}

    for name in ("alternative_allowed", "exception_allowed"):
        assert cases[name]["exit"] == 0 and cases[name]["report"]["results"][0]["allowed"], cases
    for name in ("conjunction_denied", "exception_denied"):
        assert cases[name]["exit"] == 1 and not cases[name]["report"]["results"][0]["allowed"], cases
    for name in ("invalid_symbol", "composite_policy_entry", "outside"):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "30.4.4", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
