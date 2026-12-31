"""Run positive, forbidden-dependency, and scope fixtures in the pinned Import Linter environment."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/python-import-boundary/check.py"


def run(workspace, *extra):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace),
         "--package", "f1_import_fixture", "--layers", "presentation", "core", *extra],
        check=False, capture_output=True, text=True, timeout=35,
    )


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-import-probe-") as folder:
        workspace = Path(folder) / "workspace"
        package = workspace / "f1_import_fixture"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("raise RuntimeError('fixture package must not execute')\n")
        (workspace / "click.py").write_text("raise RuntimeError('unrelated dependency shadow must not execute')\n")
        (package / "presentation.py").write_text("from .core import VALUE\n")
        core = package / "core.py"
        core.write_text("VALUE = 1\n")
        positive = run(workspace)
        if positive.returncode != 0 or "1 kept, 0 broken" not in positive.stdout:
            raise SystemExit(f"The authorized dependency failed: {positive.stdout}{positive.stderr}")

        # A bottom layer may reach the top only indirectly. The audit must show both edges.
        (package / "presentation.py").write_text("SHOW = 1\n")
        core.write_text("from .helper import SHOW\n")
        (package / "helper.py").write_text("from .presentation import SHOW\n")
        negative = run(workspace)
        chain = ["f1_import_fixture.core", "f1_import_fixture.helper", "f1_import_fixture.presentation"]
        if negative.returncode != 1 or "0 kept, 1 broken" not in negative.stdout or not all(
            entry in negative.stdout for entry in chain
        ):
            raise SystemExit(f"The forbidden dependency went undetected: {negative.stdout}{negative.stderr}")

        outside = Path(folder) / "outside.py"
        outside.write_text("raise RuntimeError('unapproved data must not be read or executed')\n")
        (package / "escape.py").symlink_to(outside)
        scope = run(workspace)
        if scope.returncode != 2:
            raise SystemExit(f"The tool accepted a linked source: {scope.stdout}{scope.stderr}")

        print(json.dumps({"status": "passed", "regular_import": positive.returncode,
                          "forbidden_indirect_import": negative.returncode, "reported_chain": chain,
                          "linked_source_refused": scope.returncode, "target_execution": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
