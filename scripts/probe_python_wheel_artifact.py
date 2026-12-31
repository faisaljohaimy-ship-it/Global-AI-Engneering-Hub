"""Exercise a real wheel RECORD pass, a modified file, and inconsistent metadata."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from wheel.wheelfile import WheelFile


FILENAME = "fixture_pkg-1.0-py3-none-any.whl"
PAYLOAD = "fixture_pkg/__init__.py"
DIST_INFO = "fixture_pkg-1.0.dist-info"


def create(path, release="1.0"):
    with WheelFile(path, "w") as wheel:
        wheel.writestr(PAYLOAD, "raise AssertionError('artifact must never be imported')\n")
        wheel.writestr(f"{DIST_INFO}/METADATA",
                       f"Metadata-Version: 2.1\nName: fixture-pkg\nVersion: {release}\n")
        wheel.writestr(f"{DIST_INFO}/WHEEL",
                       "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")


def modify_payload(source, target):
    with ZipFile(source) as base, ZipFile(target, "w") as copy:
        for info in base.infolist():
            data = base.read(info)
            if info.filename == PAYLOAD:
                data = data.replace(b"AssertionError", b"TypeError     ")
            copy.writestr(info, data)


def probe(runtime, tool):
    with tempfile.TemporaryDirectory(prefix="f1-wheel-artifact-") as folder:
        workspace = Path(folder)
        cases = {}
        for case in ("valid", "modified", "inconsistent"):
            (workspace / case).mkdir()
        create(workspace / "valid" / FILENAME)
        create(workspace / "inconsistent" / FILENAME, release="2.0")
        modify_payload(workspace / "valid" / FILENAME, workspace / "modified" / FILENAME)
        scenarios = (
            ("valid", 0, ""),
            ("modified", 1, "Hash mismatch for file"),
            ("inconsistent", 1, "METADATA name or version disagrees"),
        )
        for name, code, reason in scenarios:
            result = subprocess.run(
                [sys.executable, "-B", "-P", str(tool), "--workspace", folder, "--entry", f"{name}/{FILENAME}"],
                env={"PYTHONPATH": str(runtime)}, capture_output=True, text=True, timeout=15, check=False,
            )
            data = json.loads(result.stdout)
            if result.returncode != code or reason not in data.get("reason", ""):
                raise RuntimeError(f"{name} returned {result.returncode}: {result.stdout} {result.stderr}")
            if code == 0 and (data["verified_files"], data["tags"]) != (3, ["py3-none-any"]):
                raise RuntimeError(f"unexpected verified wheel contents: {data}")
            cases[name] = {"exit": result.returncode, **data}
    return {"status": "passed", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/python-wheel-artifact/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.runtime.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
