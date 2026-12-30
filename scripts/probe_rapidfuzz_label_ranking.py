"""Replay actual Arabic, English and NFC label ranking through compiled RapidFuzz."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/rapidfuzz-label-ranking/check.py"


def run_case(workspace, name):
    result = subprocess.run(
        [sys.executable, "-I", "-B", TOOL, workspace, name],
        capture_output=True, text=True, check=False, timeout=8,
        env={"HOME": str(workspace.parent), "TMPDIR": str(workspace.parent),
             "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
    )
    return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}


def main():
    cases = {}
    arabic = {
        "query": "ملف", "labels": ["مرف", "خلف", "ملف", "ملفات"],
        "expected_order": [2, 0, 1, 3], "expected_distances": [0, 1, 1, 2],
    }
    english = {
        "query": "cat", "labels": ["hat", "cat", "bat", "carts"],
        "expected_order": [1, 0, 2, 3], "expected_distances": [0, 1, 1, 2],
    }
    nfc = {
        "query": "ا" + chr(0x654) + "ثر", "labels": ["أثر", "اثر", "أثري"],
        "expected_order": [0, 1, 2], "expected_distances": [0, 1, 1],
    }
    with tempfile.TemporaryDirectory(prefix="rapidfuzz-fixtures-") as folder:
        root = Path(folder)
        workspace = root / "project"
        workspace.mkdir()
        path = workspace / "fixture.json"
        for name, fixture, exit_code in (
            ("arabic_ties", arabic, 0),
            ("english_ties", english, 0),
            ("arabic_nfc", nfc, 0),
            ("max_distance", {
                "query": "a" * 64, "labels": ["b" * 64, "a" * 64],
                "expected_order": [1, 0], "expected_distances": [0, 64],
            }, 0),
            ("english_case_preserved", {
                "query": "Cat", "labels": ["cat", "Cat", "hat"],
                "expected_order": [1, 0, 2], "expected_distances": [0, 1, 1],
            }, 0),
            ("tie_order_mismatch", {**arabic, "expected_order": [2, 1, 0, 3]}, 1),
            ("distance_mismatch", {**english, "expected_distances": [0, 1, 1, 3]}, 1),
            ("duplicate_after_nfc", {**nfc, "labels": ["أثر", nfc["query"], "أثري"]}, 2),
            ("control_character", {**arabic, "labels": ["ملف" + chr(0x2066), "خلف"]}, 2),
            ("invalid_permutation", {**arabic, "expected_order": [2, 0, 0, 3]}, 2),
            ("invalid_distance", {**arabic, "expected_distances": [0, True, 1, 2]}, 2),
            ("oversize_label", {**arabic, "query": "م" * 65}, 2),
        ):
            path.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")
            cases[name] = run_case(workspace, path.name)
            assert cases[name]["exit"] == exit_code, (name, cases[name])
            if exit_code == 0:
                assert cases[name]["report"]["order"] == fixture["expected_order"]
                assert cases[name]["report"]["distances"] == fixture["expected_distances"]
                assert cases[name]["report"]["backend"] == "metrics_cpp"
            if exit_code == 2:
                assert cases[name]["report"] is None
        path.write_text('{"query":"file", "query":"label"}', encoding="utf-8")
        cases["duplicate_json_key"] = run_case(workspace, path.name)
        path.write_text(" " * 4097, encoding="utf-8")
        cases["oversize_fixture"] = run_case(workspace, path.name)
        outside = root / "outside.json"
        outside.write_text(json.dumps(english), encoding="utf-8")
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
            "duplicate_json_key", "oversize_fixture", "outside", "absolute",
            "symlink", "directory_symlink", "hardlink", "fifo",
        )), cases
        assert cases["tie_order_mismatch"]["report"]["order"] == arabic["expected_order"]
        assert cases["distance_mismatch"]["report"]["distances"] == english["expected_distances"]

    print(json.dumps({"status": "passed", "version": "3.14.7", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
