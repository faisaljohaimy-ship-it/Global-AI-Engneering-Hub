"""Read-only Notebook v4 serialization review, adapted from the OpenAI Cookbook."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import sys


MAX_BYTES = 2 * 1024 * 1024
MAX_FILES = 16


def unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def reject_constant(_value: str) -> None:
    raise ValueError("JSON numbers must be finite")


def serialization(path: Path, root: Path, nbformat: object) -> tuple[str, str | None]:
    candidate = path.resolve(strict=True)
    if path.suffix != ".ipynb" or path.is_symlink() or not candidate.is_relative_to(root):
        return "path-outside-scope", None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(candidate, flags), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return "regular-file-required", None
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return "file-size-limit", None
    notebook = json.loads(data.decode("utf-8"), object_pairs_hook=unique_json_object,
                          parse_constant=reject_constant)
    if not isinstance(notebook, dict):
        return "notebook-object-required", None
    major = notebook.get("nbformat")
    minor = notebook.get("nbformat_minor")
    if type(major) is not int or major != 4 or type(minor) is not int or not 0 <= minor <= nbformat.v4.nbformat_minor:
        return "unsupported-notebook-version", None
    # Modern notebooks require explicit, unique IDs. Do not leave validation
    # success up to any implicit in-memory normalization in nbformat.
    cells = notebook.get("cells")
    if minor >= 5 and isinstance(cells, list):
        ids: set[str] = set()
        for number, cell in enumerate(cells):
            value = cell.get("id") if isinstance(cell, dict) else None
            if not isinstance(value, str) or not value or value in ids:
                return "invalid-cell-id", f"/cells/{number}/id"
            ids.add(value)
    try:
        nbformat.validate(notebook, version=major, version_minor=minor)
    except nbformat.ValidationError as error:
        parts = [str(part).replace("~", "~0").replace("/", "~1") for part in error.absolute_path]
        return "invalid-notebook-schema", "/" + "/".join(parts)
    return "valid", None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook", metavar="NOTEBOOK", nargs="+", type=Path)
    args = parser.parse_args()
    if len(args.notebook) > MAX_FILES:
        parser.error(f"at most {MAX_FILES} explicit notebooks per review")
    try:
        import nbformat
    except ImportError:
        print(json.dumps({"status": "unavailable", "reason": "locked nbformat environment required"}))
        return 2
    root = Path.cwd().resolve()
    checks = []
    for path in args.notebook:
        try:
            result, schema_path = serialization(path, root, nbformat)
        except (OSError, UnicodeError, ValueError, RecursionError):
            result, schema_path = "unreadable-or-malformed-json", None
        checks.append({"file": path.name, "result": result, "schema_path": schema_path})
    passed = all(check["result"] == "valid" for check in checks)
    print(json.dumps({"status": "passed" if passed else "failed", "checks": checks}, ensure_ascii=False))
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
