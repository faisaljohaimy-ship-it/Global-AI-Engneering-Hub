---
name: pyproject-static-metadata-review
description: Audit inline PEP 621 Python project metadata in a pyproject.toml file without invoking a build backend.
---

Use `tools/pyproject-static-metadata/check.py --input PATH --wheels DIRECTORY`
for a scoped PEP 621 metadata audit. Require the reviewed wheels and an explicitly
selected `pyproject.toml`. Report the metadata verdict, input digest, and any
dynamic or file-based fields that require separate review. Keep the project
untouched and leave dependency resolution and build execution out of scope.
