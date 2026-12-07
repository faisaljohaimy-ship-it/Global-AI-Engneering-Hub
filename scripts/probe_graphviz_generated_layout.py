"""Replay generated Graphviz layouts and mismatch/refusal cases with synthetic data."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ADAPTER = Path(__file__).resolve().parents[1] / "tools/graphviz-generated-layout/check.py"
GRAPH = {"nodes": ["alpha", "beta", "gamma"], "edges": [["alpha", "beta"], ["beta", "gamma"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=Path)
    parser.add_argument("viz_archive", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="f1-graphviz-probe-") as folder:
        root = Path(folder)
        workspace = root / "input"
        workspace.mkdir()
        fixtures = {
            "valid.json": GRAPH,
            "reordered.json": {"nodes": GRAPH["nodes"][::-1], "edges": GRAPH["edges"][::-1]},
            "more-edges.json": {"nodes": GRAPH["nodes"], "edges": GRAPH["edges"] + [["alpha", "gamma"]]},
            "escaped-node.json": {"nodes": ["alpha;", "beta"], "edges": [["alpha;", "beta"]]},
            "unknown-endpoint.json": {"nodes": ["alpha"], "edges": [["alpha", "absent"]]},
            "repeat-edge.json": {"nodes": ["alpha", "beta"], "edges": [["alpha", "beta"], ["alpha", "beta"]]},
            "dot-keywords.json": {"nodes": ["graph", "node"], "edges": [["graph", "node"]]},
        }
        for name, data in fixtures.items():
            (workspace / name).write_text(json.dumps(data), encoding="utf-8")
        (workspace / "duplicate-field.json").write_text('{"nodes":["alpha"],"nodes":["beta"],"edges":[]}')
        outside = root / "outside.json"
        outside.write_text(json.dumps(GRAPH), encoding="utf-8")
        (workspace / "linked.json").symlink_to(outside)
        wrong_archive = root / "wrong.tgz"
        wrong_archive.write_bytes(b"synthetic wrong npm archive")
        original = {item.name: item.read_bytes() for item in workspace.iterdir() if not item.is_symlink()}

        def run(name, expected_nodes=3, expected_edges=2, archive=args.viz_archive):
            cmd = [
                sys.executable, "-I", "-B", ADAPTER, "--workspace", workspace, "--node", args.node,
                "--viz-archive", archive, "--expect-nodes", str(expected_nodes),
                "--expect-edges", str(expected_edges), name,
            ]
            result = subprocess.run(cmd, cwd=workspace, capture_output=True, check=False, text=True,
                                    timeout=22, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": folder})
            assert not result.stderr and folder not in result.stdout
            assert not any(word in result.stdout for word in ("alpha", "beta", "gamma", "digraph"))
            return {"exit": result.returncode, **json.loads(result.stdout)}

        cases = {
            "layout": run("valid.json"),
            "reordered-inventory": run("reordered.json"),
            "different-topology": run("more-edges.json", 3, 3),
            "count-mismatch": run("valid.json", 3, 3),
            "reserved-dot-identifiers": run("dot-keywords.json", 2, 1),
            "disallowed-text": run("escaped-node.json", 2, 1),
            "unknown-endpoint": run("unknown-endpoint.json", 1, 1),
            "duplicate-edge": run("repeat-edge.json", 2, 2),
            "duplicate-json-field": run("duplicate-field.json", 1, 0),
            "outside": run("../outside.json"),
            "linked": run("linked.json"),
            "wrong-archive": run("valid.json", archive=wrong_archive),
        }
        unchanged = original == {item.name: item.read_bytes() for item in workspace.iterdir() if not item.is_symlink()}
        unchanged = unchanged and (workspace / "linked.json").readlink() == outside
    assert unchanged
    assert cases["layout"]["exit"] == 0 and cases["layout"]["byte_stable"]
    assert cases["layout"] == cases["reordered-inventory"]
    assert cases["different-topology"]["exit"] == 0
    assert cases["different-topology"]["layout_sha256"] != cases["layout"]["layout_sha256"]
    assert cases["count-mismatch"]["exit"] == 1 and cases["count-mismatch"]["edges"] == 2
    assert cases["reserved-dot-identifiers"]["exit"] == 0
    for name in ("disallowed-text", "unknown-endpoint", "duplicate-edge", "duplicate-json-field",
                 "outside", "linked", "wrong-archive"):
        assert cases[name]["exit"] == 2 and cases[name]["status"] == "refused", cases
    print(json.dumps({"status": "passed", "input_unchanged": unchanged, "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
