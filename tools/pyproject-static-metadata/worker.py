"""Check only the supplied inline project metadata inside the Governor."""

import json
from pathlib import Path
import sys
import tomllib
import warnings


def validate(document, metadata_type):
    from packaging.utils import InvalidName, canonicalize_name

    project = document.get("project")
    if not isinstance(project, dict):
        return 1, {"status": "invalid", "reason": "missing-project-table"}
    name = project.get("name")
    if not isinstance(name, str) or not name:
        return 1, {"status": "invalid", "reason": "invalid-project-name"}
    if project.get("dynamic"):
        return 1, {"status": "invalid", "reason": "dynamic-metadata-out-of-scope"}
    readme = project.get("readme")
    license_field = project.get("license")
    if ("license-files" in project or isinstance(readme, str)
            or any(isinstance(field, dict) and "file" in field for field in (readme, license_field))):
        return 1, {"status": "invalid", "reason": "file-metadata-out-of-scope"}
    groups = project.get("entry-points")
    if isinstance(groups, dict) and {"console_scripts", "gui_scripts"}.intersection(groups):
        return 1, {"status": "invalid", "reason": "reserved-entry-point-group"}
    extras = project.get("optional-dependencies")
    if isinstance(extras, dict):
        try:
            normalized = {canonicalize_name(extra, validate=True) for extra in extras}
        except InvalidName:
            return 1, {"status": "invalid", "reason": "invalid-extra-name"}
        if len(normalized) != len(extras):
            return 1, {"status": "invalid", "reason": "duplicate-extra-name"}
    with warnings.catch_warnings(record=True) as notes:
        warnings.simplefilter("always")
        metadata = metadata_type.from_pyproject(document, project_dir="metadata-root", allow_extra_keys=False)
        if metadata.version is None:
            return 1, {"status": "invalid", "reason": "missing-project-version"}
        headers = metadata.as_rfc822()
    if notes:
        return 1, {"status": "invalid", "reason": "metadata-validation-warning"}
    return 0, {
        "status": "valid",
        "name": str(headers["Name"]),
        "version": str(headers["Version"]),
        "requires_python": str(headers.get("Requires-Python", "")),
        "requires_dist_headers": len(headers.get_all("Requires-Dist", [])),
        "extras_headers": len(headers.get_all("Provides-Extra", [])),
    }


def main():
    sys.path[:0] = sys.argv[1:]
    from pyproject_metadata import ConfigurationError, StandardMetadata

    try:
        document = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        code, result = 1, {"status": "invalid", "reason": "invalid-toml"}
    else:
        try:
            code, result = validate(document, StandardMetadata)
        except ConfigurationError:
            code, result = 1, {"status": "invalid", "reason": "invalid-project-metadata"}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
