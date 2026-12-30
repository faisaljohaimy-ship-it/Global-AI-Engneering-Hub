"""Run actual Biome on correct and drifting CSS and JavaScript fixtures."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    binary = sys.argv[1]
    tool = Path(__file__).resolve().parents[1] / "tools/biome-format-drift/check.py"
    fixtures = {
        "accept-css": ("fixture.css", "a {\n  color: red;\n}\n", 0),
        "drift-css": ("fixture.css", "a{color:red}\n", 1),
        "accept-js": ("fixture.js", "const f = (x) => x + 1;\n", 0),
        "drift-js": ("fixture.js", "const f=(x)=>x+1;\n", 1),
    }
    results = {}
    with TemporaryDirectory(prefix="f1-biome-") as directory:
        workspace = Path(directory)
        config = workspace / "biome.json"
        config.write_text("{invalid config, inaccessible to the tool}", encoding="utf-8")
        for case, (name, source, expected) in fixtures.items():
            path = workspace / name
            path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(tool), "--binary", binary, "--workspace", str(workspace), "--source", name],
                capture_output=True, text=True, check=False, timeout=20,
            )
            report = json.loads(result.stdout)
            assert result.returncode == expected, report
            assert path.read_text(encoding="utf-8") == source
            results[case] = {"exit": result.returncode, **report}
    print(json.dumps({"status": "passed", "cases": results, "workspace_changes": 0, "invalid_project_config_ignored": True}, indent=2))


if __name__ == "__main__":
    main()
