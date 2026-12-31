# Deterministic generated Graphviz layout

Represent a graph as one JSON object with `nodes` (1–24 unique identifiers) and `edges` (0–48 unique directed pairs). Identifiers use only lowercase ASCII letters, ASCII digits and underscores, with a lowercase letter first. The tool emits fixed Graphviz DOT attributes from that data, runs the pinned Graphviz `dot` engine twice, verifies measured topology and compares node and edge counts to the declared contract. The receipt contains counts, layout bounds and a digest.

Use the official `@viz-js/viz` npm archive `3.31.0` with SHA-256 `7dc0189874849cca2fed7cbe88bf334cd0e6e012db16657794a812ad6f2b8c70`. The adapter loads only its reviewed `dist/viz.cjs` member, which embeds Graphviz 16.1.0. Use the reused official Node `24.23.0` Linux x64 binary with SHA-256 `20cde0b1c49e2e26eb1807a4db216f18b015dd4c94e7a04fcab6b1bbaed35ec7`. A read-only Node executable and the seven exact Linux host runtime files in the adapter are required.

Bubblewrap uses an empty network and working directory. Node grants reads only to the fixed worker and the reviewed bundle. No host Graphviz executable, plugin directory, font directory, or image resource is mounted. Layout receives generated DOT with a fixed empty label and fixed-size nodes.

```sh
python3 -I -B scripts/probe_graphviz_generated_layout.py /path/to/reviewed/node /path/to/viz-3.31.0.tgz
```

[Viz.js npm release](https://www.npmjs.com/package/@viz-js/viz/v/3.31.0) · [Pinned Viz.js source](https://github.com/mdaines/viz-js/tree/c8ce050d28eb0dc1ed1629ea32ab7f3dc117db0f) · [Graphviz plain output](https://graphviz.org/docs/outputs/plain/) · [Graphviz 16.1.0 source](https://gitlab.com/graphviz/graphviz/-/tree/e41c710710be080ad37af1b51c6e2f8beffa9ee5)
