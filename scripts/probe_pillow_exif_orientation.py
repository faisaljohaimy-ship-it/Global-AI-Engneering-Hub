"""Replay Pillow's EXIF mapping and fixture bounds without reading an image file."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ORIENTATIONS = (
    ("red", "green", "blue", "yellow"),
    ("green", "red", "yellow", "blue"),
    ("yellow", "blue", "green", "red"),
    ("blue", "yellow", "red", "green"),
    ("red", "blue", "green", "yellow"),
    ("blue", "red", "yellow", "green"),
    ("yellow", "green", "blue", "red"),
    ("green", "yellow", "red", "blue"),
)
TOOL = Path(__file__).resolve().parents[1] / "tools/pillow-exif-orientation/check.py"


def fixture_for(orientation, width=33, height=21):
    return {
        "size": [width, height],
        "orientation": orientation,
        "expected_size": [height, width] if orientation >= 5 else [width, height],
        "expected_corners": list(ORIENTATIONS[orientation - 1]),
    }


def run_case(workspace, name):
    result = subprocess.run(
        [sys.executable, "-I", "-B", TOOL, workspace, name],
        capture_output=True, text=True, check=False, timeout=8,
        env={"HOME": str(workspace.parent), "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
    )
    return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}


def main():
    cases = {}
    with tempfile.TemporaryDirectory(prefix="pillow-exif-fixtures-") as folder:
        root = Path(folder)
        workspace = root / "project"
        workspace.mkdir()
        path = workspace / "fixture.json"

        def check(name, fixture, exit_code):
            path.write_text(json.dumps(fixture), encoding="utf-8")
            cases[name] = run_case(workspace, path.name)
            assert cases[name]["exit"] == exit_code, (name, cases[name])
            if exit_code == 0:
                assert cases[name]["report"]["size"] == fixture["expected_size"]
                assert cases[name]["report"]["corners"] == fixture["expected_corners"]
                assert cases[name]["report"]["orientation_after"] == (
                    1 if fixture["orientation"] == 1 else None
                )

        for orientation in range(1, 9):
            check(f"orientation_{orientation}", fixture_for(orientation), 0)
        check("minimum_size", fixture_for(6, 16, 16), 0)
        check("maximum_size", fixture_for(8, 128, 128), 0)
        check("wrong_dimensions", {**fixture_for(6), "expected_size": [33, 21]}, 1)
        check("wrong_direction", {
            **fixture_for(6, 21, 21), "expected_corners": list(ORIENTATIONS[7]),
        }, 1)
        check("orientation_out_of_range", {**fixture_for(6), "orientation": 9}, 2)
        check("invalid_corner", {**fixture_for(6), "expected_corners": ["red"] * 4}, 2)
        check("invalid_boolean", {**fixture_for(6), "orientation": True}, 2)
        path.write_text('{"size":[33,21], "size":[21,33]}', encoding="utf-8")
        cases["duplicate_key"] = run_case(workspace, path.name)
        path.write_text(" " * 2049, encoding="utf-8")
        cases["oversize_json"] = run_case(workspace, path.name)
        outside = root / "outside.json"
        outside.write_text(json.dumps(fixture_for(6)), encoding="utf-8")
        (workspace / "linked.json").symlink_to(outside)
        (workspace / "linked_directory").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.json")
        os.mkfifo(workspace / "pipe.json")
        for name, candidate in (
            ("outside", "../outside.json"),
            ("absolute", outside),
            ("symlink", "linked.json"),
            ("directory_symlink", "linked_directory/outside.json"),
            ("hardlink", "hardlink.json"),
            ("fifo", "pipe.json"),
        ):
            cases[name] = run_case(workspace, candidate)
        assert all(cases[name] == {"exit": 2, "report": None} for name in (
            "duplicate_key", "oversize_json", "outside", "absolute",
            "symlink", "directory_symlink", "hardlink", "fifo",
        )), cases
        assert cases["wrong_direction"]["report"]["status"] == "geometry-mismatch"
        assert not list(workspace.glob("*.jpg")), "checker wrote a JPEG to the fixture workspace"

    print(json.dumps({"status": "passed", "version": "13.0.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
