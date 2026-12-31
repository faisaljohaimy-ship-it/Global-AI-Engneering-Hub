"""Replay the offline shortest-path fixtures against the reviewed NetworkX wheel."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def command_fixture(nodes, edges, source, target, expected):
    return {"nodes": nodes, "edges": edges, "source": source, "target": target, "expected_distance": expected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    runtime = parser.parse_args().runtime.resolve(strict=True)
    checker = Path(__file__).resolve().parents[1] / "tools/networkx-shortest-path-check/check.py"
    nodes = ["start", "b", "a", "end"]
    edges = [["start", "end", 9], ["start", "b", 2], ["b", "end", 3],
             ["start", "a", 1], ["a", "end", 4], ["a", "start", 1]]
    base = command_fixture(nodes, edges, "start", "end", 5)
    accepted = {
        "least_weight_and_stable_tie": (base, 5, ["start", "a", "end"]),
        "stable_tie_reordered_input": ({**base, "edges": edges[::-1], "nodes": nodes[::-1]}, 5, ["start", "a", "end"]),
        "reverse_unreachable": ({**base, "source": "end", "target": "start", "expected_distance": None}, None, None),
        "identity_path": ({**base, "target": "start", "expected_distance": 0}, 0, ["start"]),
        "positive_cycle_off_path": ({**base, "source": "a", "target": "b", "expected_distance": 3}, 3, ["a", "start", "b"]),
    }
    rejected = {
        "negative_weight": {**base, "edges": [["start", "end", -1]]},
        "zero_weight": {**base, "edges": [["start", "end", 0]]},
        "boolean_weight": {**base, "edges": [["start", "end", True]]},
        "duplicate_directed_edge": {**base, "edges": edges + [edges[0]]},
        "undeclared_node": {**base, "edges": [["start", "unknown", 1]]},
        "self_edge": {**base, "edges": [["start", "start", 1]]},
        "boolean_expected_distance": {**base, "expected_distance": True},
        "too_many_nodes": {**base, "nodes": [*nodes, *(f"overflow{i}" for i in range(29))]},
    }
    results = {}
    with tempfile.TemporaryDirectory(prefix="f1-networkx-probe-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        workspace.mkdir()
        fixture = workspace / "graph.json"

        def invoke(label, filename=fixture.name, wheelhouse=runtime):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(checker), "--workspace", str(workspace),
                 "--runtime", str(wheelhouse), filename],
                capture_output=True, text=True, check=False, timeout=12,
                env={"PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C.UTF-8"},
            )
            results[label] = {"exit": result.returncode,
                              "report": json.loads(result.stdout) if result.stdout else None}

        for name, values in {**{key: case[0] for key, case in accepted.items()}, **rejected}.items():
            original = json.dumps(values)
            fixture.write_text(original, encoding="utf-8")
            invoke(name)
            assert fixture.read_text(encoding="utf-8") == original, name
        fixture.write_text(json.dumps({**base, "expected_distance": 9}), encoding="utf-8")
        invoke("false_weight_expectation")
        fixture.write_text(json.dumps({**base, "expected_distance": None}), encoding="utf-8")
        invoke("false_unreachable_expectation")
        original = json.dumps(base)
        fixture.write_text(original.replace('"source":', '"source": "end", "source":', 1), encoding="utf-8")
        invoke("duplicate_json_key")
        outside = root / "outside.json"
        outside.write_text(original, encoding="utf-8")
        invoke("outside_workspace", "../outside.json")
        (workspace / "linked.json").symlink_to(outside)
        invoke("linked_fixture", "linked.json")
        os.link(outside, workspace / "hardlinked.json")
        invoke("hardlinked_fixture", "hardlinked.json")
        fixture.write_bytes(b" " * (12 * 1024 + 1))
        invoke("oversize_fixture")
        fixture.write_text(original, encoding="utf-8")
        modified = root / "modified"
        modified.mkdir()
        wheel = runtime / "networkx-3.7-py3-none-any.whl"
        raw = wheel.read_bytes()
        (modified / wheel.name).write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        invoke("same_size_tampered_wheel", wheelhouse=modified)

    for name, (_, distance, path) in accepted.items():
        assert results[name] == {"exit": 0, "report": {
            "version": "3.7", "directed": True, "distance": distance, "path": path, "matched": True,
        }}, (name, results[name])
    for name in ("false_weight_expectation", "false_unreachable_expectation"):
        assert results[name] == {"exit": 1, "report": {
            "version": "3.7", "directed": True, "distance": 5, "path": ["start", "a", "end"], "matched": False,
        }}, (name, results[name])
    for name in (*rejected, "duplicate_json_key", "outside_workspace", "linked_fixture", "hardlinked_fixture",
                 "oversize_fixture", "same_size_tampered_wheel"):
        assert results[name] == {"exit": 2, "report": None}, (name, results[name])
    print(json.dumps({"status": "passed", "version": "3.7", "cases": results}, indent=2))


if __name__ == "__main__":
    main()
