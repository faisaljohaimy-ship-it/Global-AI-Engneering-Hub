"""Accept an additive OpenAPI change and reject an operation removal on synthetic specs."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    tool = Path(__file__).resolve().parent.parent / "tools/oasdiff-contract/check.py"
    baseline = {
        "openapi": "3.0.3",
        "info": {"title": "Synthetic store", "version": "1.0.0"},
        "paths": {
            "/items": {"get": {"responses": {"200": {"description": "Items listed"}}}},
        },
    }
    additive = deepcopy(baseline)
    additive["paths"]["/status"] = {"get": {"responses": {"200": {"description": "Alive"}}}}
    breaking = deepcopy(baseline)
    breaking["paths"]["/items"] = {}
    external = deepcopy(baseline)
    external["paths"]["/items"] = {"$ref": "http://127.0.0.1:1/items.json"}

    with TemporaryDirectory(prefix="gaie-oasdiff-probe-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        for filename, spec in (
            ("baseline.json", baseline), ("additive.json", additive),
            ("breaking.json", breaking), ("external.json", external), ("../outside.json", additive),
        ):
            (workspace / filename).write_text(json.dumps(spec), encoding="utf-8")

        cases = {}
        for label, filename in (
            ("additive", "additive.json"), ("removed", "breaking.json"),
            ("external_reference", "external.json"), ("outside_workspace", "../outside.json"),
        ):
            result = subprocess.run(
                [sys.executable, tool, binary, workspace, "baseline.json", filename],
                text=True,
                capture_output=True,
                check=False,
                env={"HOME": directory, "LANG": "C.UTF-8", "PATH": os.defpath},
                timeout=10,
            )
            cases[label] = {
                "exit": result.returncode,
                "changes": json.loads(result.stdout) if result.stdout.strip() else [],
            }

    assert cases["additive"] == {"exit": 0, "changes": []}, cases
    assert cases["removed"]["exit"] == 1, cases
    assert any(
        change["id"] == "api-removed-without-deprecation" and change["path"] == "/items"
        for change in cases["removed"]["changes"]
    ), cases
    assert cases["external_reference"] == {"exit": 2, "changes": []}, cases
    assert cases["outside_workspace"] == {"exit": 2, "changes": []}, cases
    print(json.dumps({"status": "passed", "version": "1.41.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
