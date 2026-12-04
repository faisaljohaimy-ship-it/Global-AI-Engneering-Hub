"""Verify that identical successful Python entries can pass or fail a startup budget."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def probe(runtime, tool):
    with tempfile.TemporaryDirectory(prefix="f1-python-startup-") as folder:
        workspace = Path(folder)
        app = workspace / "app"
        app.mkdir()
        script = app / "ready.py"
        (app / "ready_helper.py").write_text(
            "import time\ndef wait(delay):\n    time.sleep(delay)\n",
            encoding="utf-8",
        )
        (workspace / "pyperf.py").write_text(
            "raise AssertionError('the target workspace must not shadow the reviewed timer')\n",
            encoding="utf-8",
        )
        cases = {}
        for name, delay, expected in (("fast", 0, 0), ("slow", 0.35, 1)):
            script.write_text(
                "from pathlib import Path\n"
                "from ready_helper import wait\n"
                "assert not Path('/workspace').exists()\n"
                "assert len(Path('/proc/net/route').read_text().splitlines()) == 1\n"
                f"wait({delay})\n"
                "print('ready')\n",
                encoding="utf-8",
            )
            run = subprocess.run(
                [sys.executable, "-B", str(tool), "--runtime", str(runtime), "--workspace", folder,
                 "--entry", "app/ready.py", "--max-ms", "180"],
                capture_output=True, text=True, timeout=35, check=False,
            )
            result = json.loads(run.stdout)
            if (run.returncode, result.get("samples"), result["status"]) != (
                expected, 5, "passed" if expected == 0 else "over-budget"
            ):
                raise RuntimeError(f"{name} returned {run.returncode}: {run.stdout} {run.stderr}")
            cases[name] = {"exit": run.returncode, **result}
    return {
        "status": "passed",
        "fixture": "Nested Python entry imports a sibling and verifies its sandbox has no host workspace or IPv4 routes.",
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/pyperf-startup-budget/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.runtime.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
