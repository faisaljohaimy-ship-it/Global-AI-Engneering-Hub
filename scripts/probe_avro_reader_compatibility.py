"""Replay directional Avro schema evolution on synthetic record definitions."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/avro-reader-compatibility/check.py"
    baseline = {"type": "record", "name": "Count", "fields": [{"name": "count", "type": "int"}]}
    extended = {"name": "total", "type": "int"}
    with TemporaryDirectory(prefix="gaie-avro-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        inputs = {
            "writer.avsc": baseline,
            "compatible.avsc": {**baseline, "fields": [*baseline["fields"], {**extended, "default": 0}]},
            "required.avsc": {**baseline, "fields": [*baseline["fields"], extended]},
            "invalid-default.avsc": {**baseline, "fields": [*baseline["fields"], {**extended, "default": True}]},
            "../outside.avsc": baseline,
        }
        for name, schema in inputs.items():
            (workspace / name).write_text(json.dumps(schema), encoding="utf-8")

        def check(writer, reader):
            result = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, "--writer", writer, "--reader", reader],
                timeout=8, check=False, capture_output=True, text=True, env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

        cases = {
            "default_permits_read": check("writer.avsc", "compatible.avsc"),
            "required_breaks_read": check("writer.avsc", "required.avsc"),
            "reverse_direction": check("required.avsc", "writer.avsc"),
            "invalid_default": check("writer.avsc", "invalid-default.avsc"),
            "outside": check("writer.avsc", "../outside.avsc"),
        }
    for name in ("default_permits_read", "reverse_direction"):
        assert cases[name]["exit"] == 0 and cases[name]["report"]["compatible"], cases
    assert cases["required_breaks_read"]["exit"] == 1, cases
    assert cases["required_breaks_read"]["report"]["rules"] == ["reader_field_missing_default_value"], cases
    assert cases["invalid_default"] == cases["outside"] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "1.12.2", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
