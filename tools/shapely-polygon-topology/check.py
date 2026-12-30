"""Check one synthetic integer XY point against a fixed polygon with a hole."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat


PINS = {"shapely": "2.2.0", "numpy": "2.5.5"}
GEOS = "3.14.1"
GEOS_CAPI = "3.14.1-CAPI-1.20.5"
MAX_FIXTURE = 512
LIMIT = 16
OUTER = ((0, 0), (12, 0), (12, 12), (0, 12), (0, 0))
HOLE = ((4, 4), (8, 4), (8, 8), (4, 8), (4, 4))
CATEGORIES = ("interior", "outer_boundary", "hole_boundary", "hole", "outside")


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_fixture(workspace, entry):
    if entry.is_absolute() or ".." in entry.parts or entry.suffix != ".json":
        raise ValueError("expected a relative JSON fixture under the approved workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for name in entry.parts[:-1]:
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(entry.name, file_flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FIXTURE:
                raise ValueError("expected one regular single-link JSON fixture up to 512 bytes")
            data = source.read(MAX_FIXTURE + 1)
    finally:
        os.close(directory)
    if len(data) > MAX_FIXTURE:
        raise ValueError("fixture grew beyond its byte limit")
    return json.loads(data.decode("utf-8"), object_pairs_hook=distinct_keys)


def validate(fixture):
    if not isinstance(fixture, dict) or set(fixture) != {"point", "expected"}:
        raise ValueError("expected a point and its requested classification")
    point, expected = fixture["point"], fixture["expected"]
    if (not isinstance(point, list) or len(point) != 2
            or any(type(coordinate) is not int or not -LIMIT <= coordinate <= LIMIT for coordinate in point)):
        raise ValueError("expected two integer XY coordinates within -16 to 16")
    if expected not in CATEGORIES:
        raise ValueError("expected a supported polygon position")
    return point, expected


def evaluate(point, expected):
    if any(version(package) != pin for package, pin in PINS.items()):
        raise ValueError("expected the reviewed Shapely and NumPy wheel versions")
    from shapely import geos_capi_version_string, geos_version_string
    from shapely.geometry import Point, Polygon

    if geos_version_string != GEOS or geos_capi_version_string != GEOS_CAPI:
        raise ValueError("expected the reviewed native GEOS library and C API")

    polygon = Polygon(OUTER, [HOLE])
    location = Point(*point)
    contains = polygon.contains(location)
    covers = polygon.covers(location)
    touches = polygon.touches(location)
    outer_boundary = polygon.exterior.covers(location)
    hole_boundary = polygon.interiors[0].covers(location)
    if covers != (contains or touches) or touches != (outer_boundary or hole_boundary):
        raise ValueError("GEOS predicates disagreed for the fixed topology")
    if contains:
        category = "interior"
    elif outer_boundary:
        category = "outer_boundary"
    elif hole_boundary:
        category = "hole_boundary"
    elif Polygon(HOLE).contains(location):
        category = "hole"
    else:
        category = "outside"

    matched = category == expected
    return int(not matched), {
        "status": "matched" if matched else "topology-mismatch",
        "version": PINS["shapely"],
        "geos_version": GEOS,
        "point": point,
        "expected": expected,
        "actual": category,
        "contains": contains,
        "covers": covers,
        "touches": touches,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(*validate(read_fixture(args.workspace, args.fixture)))
    except (ImportError, OSError, RecursionError, ValueError):
        parser.exit(2, "Invalid scoped Shapely fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
