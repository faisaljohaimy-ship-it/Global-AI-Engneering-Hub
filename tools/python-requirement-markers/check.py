"""Check pinned Python dependency markers against explicitly named synthetic target environments."""

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import stat


VERSION = "26.4"
MAX_BYTES = 64 * 1024
ENV_KEYS = {
    "implementation_name", "implementation_version", "os_name", "platform_machine",
    "platform_python_implementation", "platform_release", "platform_system", "platform_version",
    "python_full_version", "python_version", "sys_platform", "extra",
}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in fixture JSON.")
        result[key] = value
    return result


def read_fixture(workspace, relative):
    path = workspace / relative
    parent = path.parent.resolve(strict=True)
    if relative.is_absolute() or not parent.is_relative_to(workspace) or path.suffix != ".json":
        raise ValueError("Expected a relative .json file within the approved workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(parent / path.name, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Expected a regular fixture file no larger than 64 KiB.")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Fixture exceeded 64 KiB while reading it.")
    return json.loads(data, object_pairs_hook=unique_keys)


def evaluate(fixture):
    from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import Version

    if not isinstance(fixture, dict) or set(fixture) != {"requirements", "targets"}:
        raise ValueError("The fixture must supply requirements and targets.")
    requirements, targets = fixture["requirements"], fixture["targets"]
    if not isinstance(requirements, list) or not 1 <= len(requirements) <= 128:
        raise ValueError("Supply between 1 and 128 pinned requirements.")
    if not isinstance(targets, dict) or not 1 <= len(targets) <= 16:
        raise ValueError("Supply between 1 and 16 explicit targets.")
    parsed = []
    for raw in requirements:
        if not isinstance(raw, str) or not 1 <= len(raw) <= 512:
            raise ValueError("Each requirement must be a short PEP 508 string.")
        req = Requirement(raw)
        entries = list(req.specifier)
        if req.url or req.extras or len(entries) != 1 or entries[0].operator != "==" or "*" in entries[0].version:
            raise ValueError("Expected exact == pins without URL or requested extras.")
        parsed.append((str(canonicalize_name(req.name, validate=True)), Version(entries[0].version), req.marker))

    reports = {}
    for target, row in sorted(targets.items()):
        if not target or len(target) > 64 or not isinstance(row, dict) or set(row) != {"environment", "expected"}:
            raise ValueError("Each named target requires environment and expected fields.")
        env, expected = row["environment"], row["expected"]
        if not isinstance(env, dict) or set(env) != ENV_KEYS or any(
            not isinstance(value, str) or len(value) > 128 for value in env.values()
        ):
            raise ValueError("Every PEP 508 target environment field must be supplied explicitly.")
        release = Version(env["python_full_version"])
        if env["python_version"] != f"{release.major}.{release.minor}":
            raise ValueError("python_version must match python_full_version major and minor.")
        if not isinstance(expected, dict) or len(expected) > 128 or any(not isinstance(pin, str) for pin in expected.values()):
            raise ValueError("Expected output must map package names to versions.")
        wanted = {str(canonicalize_name(name, validate=True)): Version(pin) for name, pin in expected.items()}
        if len(wanted) != len(expected):
            raise ValueError("The expected list has duplicate normalized names.")
        active = {}
        for name, pin, marker in parsed:
            try:
                applies = marker is None or marker.evaluate(environment=env, context="metadata")
            except (UndefinedComparison, UndefinedEnvironmentName, KeyError) as error:
                raise ValueError("The fixture contains a marker outside the explicit target context.") from error
            if applies:
                if name in active:
                    raise ValueError("Two requirements apply to the same package for one target.")
                active[name] = pin
        reports[target] = {"selected": {name: str(pin) for name, pin in active.items()}, "matches": active == wanted}
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path, help="Approved directory of synthetic fixtures")
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        if version("packaging") != VERSION:
            raise ValueError(f"Expected PyPA packaging {VERSION}.")
        fixture = read_fixture(args.workspace.resolve(strict=True), args.fixture)
        reports = evaluate(fixture)
    except (OSError, ValueError, RecursionError, PackageNotFoundError) as error:
        parser.error(str(error))
    matched = all(report["matches"] for report in reports.values())
    print(json.dumps({"version": VERSION, "matched": matched, "targets": reports}, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
