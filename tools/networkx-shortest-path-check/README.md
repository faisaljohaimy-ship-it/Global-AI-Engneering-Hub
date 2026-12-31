# Offline weighted graph fixture with NetworkX

The tool computes directed shortest-path distance with the real NetworkX Dijkstra implementation. It returns a reproducible witness path by choosing the lexicographically first optimal next node at each step. Costs are strictly positive, so the remaining optimal distance decreases at every step. A disconnected target produces null distance and path. A source that is also the target produces distance zero and a one-node path.

Use application-free synthetic data with up to 32 unique ASCII labels, 128 distinct directed edges and integer edge costs from 1 to 1,000,000. Self loops are refused. Set `expected_distance` to the desired integer or null for an unreachable target.

```json
{
  "nodes": ["start", "middle", "end"],
  "edges": [["start", "end", 9], ["start", "middle", 2], ["middle", "end", 3]],
  "source": "start",
  "target": "end",
  "expected_distance": 5
}
```

Obtain the BSD-3-Clause [NetworkX 3.7 wheel](https://pypi.org/project/networkx/3.7/) from PyPI. Its filename is `networkx-3.7-py3-none-any.whl` and its SHA-256 is `e3fd2c13a7814cee3746340d8d7f8598a67f16a58bf47fb7f8793fab6efca1b0`. The reviewed source tag points to [commit 49ca229](https://github.com/networkx/networkx/tree/49ca2290b80c1389eb4d8d8e49dcba73f8fec016). This profile uses the built-in NetworkX backend and no optional dependencies. Bubblewrap creates a fresh network namespace and mounts the pinned Debian CPython runtime, the reviewed worker and staged inputs read-only.

```sh
python3 -I -S -B tools/networkx-shortest-path-check/check.py --workspace WORKSPACE --runtime WHEELS graph.json
python3 -I -S -B scripts/probe_networkx_shortest_path.py WHEELS
```

Exit 0 confirms the expectation. Exit 1 reports the observed result and a disagreement. Exit 2 identifies refused input or unavailable execution.
