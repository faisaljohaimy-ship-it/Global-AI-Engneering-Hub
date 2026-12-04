"""Prove static attribution accepts licensed sources and flags a missing SPDX line."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


MIT = """MIT License

Copyright (c) 2026 F1 synthetic contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
"""
ATTRIBUTION = "# SPDX-FileCopyrightText: 2026 F1 synthetic contributors\n"
LICENSE = "# SPDX-License-Identifier: MIT\n"
BODY = '\nraise RuntimeError("Synthetic source must never execute")\n'


def main():
    runtime = sys.argv[1]
    checker = Path(__file__).resolve().parents[1] / "tools/fsfe-reuse-attribution/check.py"
    with TemporaryDirectory(prefix="f1-reuse-") as directory:
        workspace = Path(directory)
        licenses = workspace / "LICENSES"
        licenses.mkdir()
        (licenses / "MIT.txt").write_text(MIT, encoding="utf-8")
        (workspace / "stable.py").write_text(ATTRIBUTION + LICENSE + BODY, encoding="utf-8")
        source = workspace / "candidate.py"

        def run(content, exit_code):
            source.write_text(content, encoding="utf-8")
            result = subprocess.run([sys.executable, str(checker), "--tool-root", runtime,
                                     "--workspace", directory], capture_output=True, text=True, timeout=35)
            report = json.loads(result.stdout)
            assert result.returncode == exit_code, (result.returncode, report)
            assert report["files"] == 2, report
            return {"exit": result.returncode, **report}

        accepted = run(ATTRIBUTION + LICENSE + BODY, 0)
        assert accepted["non_compliant"] == {}, accepted
        missing = run(ATTRIBUTION + BODY, 1)
        assert missing["non_compliant"] == {"missing_licensing_info": ["/source/candidate.py"]}, missing
        print(json.dumps({
            "status": "passed", "fixture": "two synthetic source files, never executed",
            "accepted": accepted, "missing_spdx": missing,
        }, indent=2))


if __name__ == "__main__":
    main()
