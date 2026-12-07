"""Replay verified GoogleTest success and an actual C++ assertion failure."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    archive = Path(sys.argv[1]).resolve(strict=True)
    tool = Path(__file__).resolve().parent.parent / "tools/googletest-saturation/check.py"
    good = [[2147483647, 1, 2147483647], [-2147483648, -1, -2147483648], [12, -2, 10]]
    bad = [[2147483647, 1, 2147483646], *good[1:]]
    with TemporaryDirectory(prefix="gaie-googletest-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        scenarios = {
            "passing": ("passing.json", good, archive),
            "failed_assertion": ("failing.json", bad, archive),
            "invalid_shape": ("invalid.json", [[1, True, 2]], archive),
            "unverified_archive": ("archive.json", good, workspace / "other.tar.gz"),
            "outside": ("../outside.json", good, archive),
        }
        (workspace / "other.tar.gz").write_bytes(b"not the pinned artifact")
        cases = {}
        for name, (filename, data, source) in scenarios.items():
            (workspace / filename).write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, source, workspace, filename],
                check=False, timeout=35, capture_output=True, text=True, env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            cases[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

    assert cases["passing"]["exit"] == 0 and cases["passing"]["report"]["cases"] == 3, cases
    assert cases["passing"]["report"]["failed_assertions"] == 0, cases
    assert cases["failed_assertion"]["exit"] == 1 and cases["failed_assertion"]["report"]["cases"] == 3, cases
    assert cases["failed_assertion"]["report"]["failed_assertions"] == 1, cases
    for name in ("invalid_shape", "unverified_archive", "outside"):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "1.18.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
