"""Run the notebook validator on isolated, synthetic serialization cases."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


VALID = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {},
    "cells": [
        {"cell_type": "markdown", "id": "intro", "metadata": {}, "source": ["# دفتر تجريبي"]},
        {"cell_type": "code", "id": "synthetic-code", "metadata": {}, "execution_count": None, "outputs": [],
         "source": ["from pathlib import Path\n", "Path('cell-was-executed').touch()"]},
    ],
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify() -> dict:
    validator = Path(__file__).with_name("validate_notebooks.py").resolve()
    with TemporaryDirectory(prefix="f1-notebook-probe-") as folder:
        parent = Path(folder)
        root = parent / "workspace"
        root.mkdir()
        valid = root / "valid.ipynb"
        valid.write_text(json.dumps(VALID, ensure_ascii=False), encoding="utf-8")
        invalid = copy.deepcopy(VALID)
        invalid["cells"][1]["source"] = 42
        schema = root / "invalid-schema.ipynb"
        schema.write_text(json.dumps(invalid), encoding="utf-8")
        invalid = copy.deepcopy(VALID)
        invalid["cells"][1]["id"] = invalid["cells"][0]["id"]
        duplicate = root / "duplicate-id.ipynb"
        duplicate.write_text(json.dumps(invalid), encoding="utf-8")
        broken = root / "invalid-json.ipynb"
        broken.write_text("{broken", encoding="utf-8")
        unsupported = root / "unsupported.ipynb"
        unsupported.write_text(json.dumps(dict(VALID, nbformat=99)), encoding="utf-8")
        outside = parent / "outside.ipynb"
        outside.write_bytes(valid.read_bytes())
        link = root / "link.ipynb"
        link.symlink_to(outside)
        sources = (valid, schema, duplicate, broken, unsupported, outside)
        before = {path.name: digest(path) for path in sources}
        evidence = {}
        for path, expected_exit, expected_result, expected_schema_path in (
            (valid, 0, "valid", None),
            (schema, 1, "invalid-notebook-schema", "/cells/1/source"),
            (duplicate, 1, "invalid-cell-id", "/cells/1/id"),
            (broken, 1, "unreadable-or-malformed-json", None),
            (unsupported, 1, "unsupported-notebook-version", None),
            (link, 1, "path-outside-scope", None),
        ):
            run = subprocess.run([sys.executable, str(validator), "--", path.name], cwd=root,
                                 capture_output=True, text=True, timeout=12)
            result = json.loads(run.stdout)["checks"][0]
            observed = (run.returncode, result["result"], result["schema_path"])
            expected = (expected_exit, expected_result, expected_schema_path)
            if observed != expected:
                raise AssertionError(f"{path.name}: {observed!r} != {expected!r}")
            if run.stderr:
                raise AssertionError(f"{path.name}: unexpected stderr")
            evidence[path.name] = {"exit": run.returncode, **result}
        unchanged = before == {path.name: digest(path) for path in sources}
        no_cell_execution = not (root / "cell-was-executed").exists()
        if not unchanged or not no_cell_execution:
            raise AssertionError("a source changed or a notebook cell executed")
        return {"status": "passed", "checks": evidence, "inputs_unchanged": unchanged,
                "no_cell_execution": no_cell_execution, "validator_sha256": digest(validator),
                "lock_sha256": digest(validator.with_name("requirements.lock"))}


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True, ensure_ascii=False, indent=2))
