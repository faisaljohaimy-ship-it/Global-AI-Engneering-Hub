"""Replay the bounded Arrow IPC cases with the reviewed offline Python environment."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/pyarrow-ipc-roundtrip/check.py"


def fixture(labels, values, dictionary):
    return {"labels": labels, "values": values,
            "expected": {"labels": labels, "values": values, "dictionary": dictionary}}


def run(workspace, filename):
    completed = subprocess.run([sys.executable, "-I", "-B", CHECK, workspace, filename],
                               env={"HOME": str(workspace.parent), "LANG": "C.UTF-8", "ARROW_DEFAULT_MEMORY_POOL": "system"},
                               capture_output=True, check=False, text=True, timeout=8)
    return {"exit": completed.returncode, "report": json.loads(completed.stdout) if completed.stdout else None}


def assert_types(report):
    assert report["schema_preserved"] and report["batches"] == 1
    assert (report["dictionary_index_type"], report["dictionary_value_type"], report["measurement_type"]) == (
        "int8", "string", "int64",
    )
    assert len(report["ipc_sha256"]) == 64 and 0 < report["ipc_bytes"] <= 16 * 1024


def probe():
    labels = ["قمر", None, "قمر", "شمس", "شمس"]
    values = [-(2 ** 63), 0, None, 2 ** 63 - 1, -1]
    standard = fixture(labels, values, ["قمر", "شمس"])
    wrong_dictionary = fixture(labels, values, ["شمس", "قمر"])
    wrong_nulls = fixture(labels, values, ["قمر", "شمس"])
    wrong_nulls["expected"]["values"] = [-(2 ** 63), 0, 0, 2 ** 63 - 1, -1]
    cases = {}
    with TemporaryDirectory(prefix="f1-arrow-ipc-probe-") as location:
        root = Path(location)
        workspace = root / "fixtures"
        workspace.mkdir()
        data = {
            "dictionary_and_int64_limits": standard,
            "all_null_dictionary": fixture([None, None], [None, None], []),
            "dictionary_order_mismatch": wrong_dictionary,
            "null_validity_mismatch": wrong_nulls,
            "boolean_measurement": fixture(["blue"], [True], ["blue"]),
            "excess_rows": fixture(["red"] * 33, [0] * 33, ["red"]),
            "raw_ipc_payload_refused": {"ipc": "AAECAw=="},
        }
        for name, value in data.items():
            path = workspace / f"{name}.json"
            raw = json.dumps(value).encode("utf-8")
            path.write_bytes(raw)
            cases[name] = run(workspace, path.name)
            assert path.read_bytes() == raw, name
        path = workspace / "duplicate.json"
        encoded = json.dumps(standard)
        path.write_text('{"labels":["red"],' + encoded[1:], encoding="utf-8")
        outside = root / "outside.json"
        outside.write_text(encoded, encoding="utf-8")
        (workspace / "alias.json").symlink_to(outside)
        (workspace / "linked-parent").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.json")
        for name, filename in (("duplicate_json_field", path.name), ("outside_workspace", "../outside.json"),
                               ("external_symlink", "alias.json"), ("external_directory_symlink", "linked-parent/outside.json"),
                               ("external_hardlink", "hardlink.json")):
            cases[name] = run(workspace, filename)
        assert cases["dictionary_and_int64_limits"] == run(workspace, "dictionary_and_int64_limits.json")

    for name, nulls, categories in (("dictionary_and_int64_limits", (1, 1), 2),
                                    ("all_null_dictionary", (2, 2), 0)):
        report = cases[name]["report"]
        assert cases[name]["exit"] == 0 and report["status"] == "matched" and not report["differing"], cases
        assert_types(report)
        assert (report["label_nulls"], report["measurement_nulls"]) == nulls and report["dictionary_size"] == categories
    for name, differing in (("dictionary_order_mismatch", ["dictionary"]), ("null_validity_mismatch", ["values"])):
        report = cases[name]["report"]
        assert cases[name]["exit"] == 1 and report["status"] == "mismatch" and report["differing"] == differing, cases
        assert_types(report)
    interpreted = {"dictionary_and_int64_limits", "all_null_dictionary", "dictionary_order_mismatch", "null_validity_mismatch"}
    for name in cases.keys() - interpreted:
        assert cases[name] == {"exit": 2, "report": None}, cases
    return {"status": "passed", "version": "26.0.1", "cases": cases}


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
