"""Replay bounded local XY topology with native GEOS and synthetic points."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/shapely-polygon-topology/check.py"
PREDICATES = {
    "interior": (True, True, False),
    "outer_boundary": (False, True, True),
    "hole_boundary": (False, True, True),
    "hole": (False, False, False),
    "outside": (False, False, False),
}


def render(point, expected):
    return json.dumps({"point": point, "expected": expected}).encode()


def invoke(workspace, fixture, expected):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(CHECKER), str(workspace), str(fixture)],
        capture_output=True, check=False, timeout=10,
        env={"PATH": "/usr/bin:/bin", "HOME": str(workspace),
             "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
    )
    assert result.returncode == expected, (fixture, result.returncode, result.stderr)
    if expected == 2:
        assert not result.stdout
        assert result.stderr == b"Invalid scoped Shapely fixture or reviewed runtime unavailable.\n"
        return {"exit": expected, "report": None}
    assert not result.stderr
    report = json.loads(result.stdout)
    assert tuple(report[name] for name in ("contains", "covers", "touches")) == PREDICATES[report["actual"]]
    return {"exit": expected, "report": report, "stdout_sha256": sha256(result.stdout).hexdigest()}


def main():
    cases = {}
    with TemporaryDirectory(prefix="f1-shapely-") as folder:
        root = Path(folder)
        workspace = root / "fixtures"
        workspace.mkdir()
        (workspace / "nested").mkdir()
        positive = {
            "nested/interior.json": ([2, 2], "interior"),
            "side-of-hole.json": ([3, 6], "interior"),
            "outer-edge.json": ([0, 6], "outer_boundary"),
            "outer-vertex.json": ([12, 12], "outer_boundary"),
            "hole-edge.json": ([4, 6], "hole_boundary"),
            "hole-vertex.json": ([8, 8], "hole_boundary"),
            "hole-interior.json": ([6, 6], "hole"),
            "outside-left.json": ([-1, 5], "outside"),
            "integer-bounds.json": ([16, -16], "outside"),
        }
        mismatch = {
            "hole-is-not-polygon-interior.json": ([6, 6], "interior", "hole"),
            "outer-edge-is-not-strict-interior.json": ([0, 0], "interior", "outer_boundary"),
        }
        refused = {
            "float.json": render([4.0, 4], "hole_boundary"),
            "bool.json": render([True, 4], "hole_boundary"),
            "point-out-of-scope.json": render([-17, 0], "outside"),
            "three-dimensions.json": render([2, 2, 2], "interior"),
            "negative-infinite.json": b'{"point":[-Infinity,1],"expected":"outside"}',
            "wkt.json": render("POINT (2 2)", "interior"),
            "geometry-field.json": b'{"point":[2,2],"expected":"interior","polygon":"POLYGON EMPTY"}',
            "crs-field.json": b'{"point":[2,2],"expected":"interior","crs":"EPSG:4326"}',
            "unknown-expected.json": render([2, 2], "probably-inside"),
            "duplicate-key.json": b'{"expected":"interior","expected":"outside","point":[2,2]}',
            "oversized.json": b" " * 513,
            "bad-utf8.json": b"\xff",
            "geographic.geojson": b'{"type":"Point","coordinates":[2,2]}',
        }
        payloads = {name: render(*values) for name, values in positive.items()}
        payloads.update({name: render(*values[:2]) for name, values in mismatch.items()})
        payloads.update(refused)
        for name, data in payloads.items():
            (workspace / name).write_bytes(data)
        other = root / "outside.json"
        other.write_bytes(render([2, 2], "interior"))
        (workspace / "file-link.json").symlink_to(other)
        (workspace / "directory-link").symlink_to(root, target_is_directory=True)
        (workspace / "shared-link.json").hardlink_to(other)
        os.mkfifo(workspace / "pipe.json")
        snapshot = {name: (workspace / name).read_bytes() for name in payloads}
        for name, (point, position) in positive.items():
            case = invoke(workspace, name, 0)
            assert case["report"]["actual"] == position and case["report"]["point"] == point
            assert case["report"]["status"] == "matched" and case["report"]["geos_version"] == "3.14.1"
            cases[name] = case
        for name, (_, expected, actual) in mismatch.items():
            case = invoke(workspace, name, 1)
            assert case["report"]["status"] == "topology-mismatch"
            assert (case["report"]["expected"], case["report"]["actual"]) == (expected, actual)
            cases[name] = case
        for name in [
            *refused, "file-link.json", "directory-link/outside.json", "shared-link.json",
            "pipe.json", "../outside.json", str(other),
        ]:
            label = "absolute" if Path(name).is_absolute() else name
            cases[label] = invoke(workspace, name, 2)
        assert cases["nested/interior.json"] == invoke(workspace, "nested/interior.json", 0)
        assert snapshot == {name: (workspace / name).read_bytes() for name in payloads}
    print(json.dumps({"status": "passed", "version": "2.2.0", "geos_version": "3.14.1",
                      "cases": cases, "inputs_unchanged": True, "repeatable": True}, sort_keys=True))


if __name__ == "__main__":
    main()
