"""Exercise the Buf wire-compatibility guard with standalone synthetic files."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    tool = Path(__file__).resolve().parent.parent / "tools/buf-wire/check.py"
    template = 'syntax = "proto3"; package inventory.v1; message Item { %s }'
    with TemporaryDirectory(prefix="gaie-wire-probe-") as folder:
        workspace = Path(folder)
        for filename, content in {
            "base.proto": template % "int32 count = 1;",
            "compatible.proto": template % "int32 count = 1; string sku = 2;",
            "breaking.proto": template % "string count = 1;",
            "invalid.proto": "not a proto schema",
        }.items():
            (workspace / filename).write_text(content, encoding="utf-8")

        results = {}
        for case in ("compatible", "breaking", "invalid"):
            result = subprocess.run(
                [sys.executable, tool, binary, workspace, "base.proto", f"{case}.proto"],
                timeout=10,
                check=False,
                capture_output=True,
                text=True,
                env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            results[case] = {"exit": result.returncode, "result": json.loads(result.stdout) if result.stdout else None}

    assert results["compatible"] == {"exit": 0, "result": {"status": "compatible", "violations": []}}, results
    assert results["breaking"]["exit"] == 1, results
    assert results["breaking"]["result"]["violations"][0]["type"] == "FIELD_WIRE_COMPATIBLE_TYPE", results
    assert results["invalid"] == {"exit": 2, "result": None}, results
    print(json.dumps({"status": "passed", "version": "1.76.0", "cases": results}, indent=2))


if __name__ == "__main__":
    main()
