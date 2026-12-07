"""Verify a fixed Safari prefix contract and detect a different target or bad CSS."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    install = sys.argv[1]
    tool = Path(__file__).resolve().parents[1] / "tools/autoprefixer-target-review/check.py"
    css = ".input { appearance: none; }\n"
    cases = (
        ("safari_prefix", "safari 13", css, 0, 1),
        ("wrong_target", "chrome 120", css, 1, 0),
        ("malformed_source", "safari 13", ".input {", 2, None),
    )
    results = {}
    with TemporaryDirectory(prefix="f1-css-prefix-") as folder:
        workspace = Path(folder)
        (workspace / ".browserslistrc").write_text("chrome 120\n", encoding="utf-8")
        for name, target, source, expected_exit, count in cases:
            (workspace / "fixture.css").write_text(source, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(tool), "--tool-root", install, "--workspace", folder,
                 "--source", "fixture.css", "--target", target, "--require-property=-webkit-appearance"],
                capture_output=True, text=True, check=False, timeout=20,
            )
            finding = json.loads(result.stdout)
            assert result.returncode == expected_exit, finding
            assert finding.get("declarations") == count, finding
            assert (workspace / "fixture.css").read_text(encoding="utf-8") == source
            results[name] = {"exit": result.returncode, **finding}
    print(json.dumps({"status": "passed", "project_target_config_ignored": True, "cases": results}, indent=2))


if __name__ == "__main__":
    main()
