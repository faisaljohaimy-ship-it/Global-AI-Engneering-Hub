"""Calculate an optimal weighted route from one bounded synthetic graph."""

import json
from pathlib import Path
import re
import sys


LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
MAX_WEIGHT = 1_000_000


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("repeated graph fixture key")
    return result


def parse_fixture():
    values = json.loads(Path("/input/fixture.json").read_text(encoding="utf-8"), object_pairs_hook=distinct_keys)
    if not isinstance(values, dict) or set(values) != {"nodes", "edges", "source", "target", "expected_distance"}:
        raise ValueError("expected nodes, edges, source, target and expected distance")
    nodes, edges = values["nodes"], values["edges"]
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 32:
        raise ValueError("use between 1 and 32 nodes")
    if any(not isinstance(node, str) or not LABEL.fullmatch(node) for node in nodes) or len(nodes) != len(set(nodes)):
        raise ValueError("node labels must be unique bounded identifiers")
    node_set = set(nodes)
    source, target = values["source"], values["target"]
    if any(not isinstance(node, str) or node not in node_set for node in (source, target)):
        raise ValueError("source and target must name declared nodes")
    if not isinstance(edges, list) or len(edges) > 128:
        raise ValueError("use no more than 128 directed edges")
    seen = set()
    for edge in edges:
        if not isinstance(edge, list) or len(edge) != 3:
            raise ValueError("each edge requires two endpoints and a positive integer cost")
        start, end, weight = edge
        if any(not isinstance(node, str) or node not in node_set for node in (start, end)):
            raise ValueError("edges may reference only declared nodes")
        if start == end or (start, end) in seen or type(weight) is not int or not 1 <= weight <= MAX_WEIGHT:
            raise ValueError("use unique non-self edges with positive bounded integer costs")
        seen.add((start, end))
    expected = values["expected_distance"]
    if expected is not None and (type(expected) is not int or not 0 <= expected <= (len(nodes) - 1) * MAX_WEIGHT):
        raise ValueError("expect null for unreachable or a bounded nonnegative integer distance")
    return nodes, edges, source, target, expected


def evaluate(nodes, edges, source, target, expected):
    sys.path.insert(0, "/input/networkx-3.7-py3-none-any.whl")
    import networkx as nx

    if nx.__version__ != "3.7":
        raise RuntimeError("unexpected NetworkX version")
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes)
    graph.add_weighted_edges_from(edges)
    distances = nx.single_source_dijkstra_path_length(
        graph.reverse(copy=False), target, weight="weight", backend="networkx"
    )
    distance = distances.get(source)
    path = None
    if distance is not None:
        path = [source]
        current = source
        while current != target:
            # Strictly positive weights force each optimal step to decrease the distance.
            current = min(
                next_node for next_node, data in graph[current].items()
                if next_node in distances and data["weight"] + distances[next_node] == distances[current]
            )
            path.append(current)
    matched = distance == expected
    print(json.dumps({"version": nx.__version__, "directed": True, "distance": distance,
                      "path": path, "matched": matched}, sort_keys=True))
    return int(not matched)


if __name__ == "__main__":
    try:
        fixture = parse_fixture()
    except (ValueError, RecursionError):
        raise SystemExit(2) from None
    raise SystemExit(evaluate(*fixture))
