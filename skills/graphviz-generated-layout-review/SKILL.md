---
name: graphviz-generated-layout-review
description: Measure deterministic Graphviz dot layout for a bounded generated graph from explicit JSON nodes and directed edges.
---

Select one reviewed local JSON graph with a `nodes` array and an `edges` array of directed pairs. Use the local pinned Node and Viz.js release documented in the adapter README. Set the expected node and edge counts independently.

```sh
python3 -I -B tools/graphviz-generated-layout/check.py --workspace WORKSPACE \
  --node REVIEWED_NODE --viz-archive REVIEWED_VIZ \
  --expect-nodes 3 --expect-edges 2 graph.json
```

Report measured inventory, plain layout digest and whether the count contract passed. Arbitrary DOT, custom attributes, image resources and general visual export are outside this workflow.
