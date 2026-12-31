# Fixed local Shapely topology

Verify the classification of one synthetic integer XY point against a fixed square polygon with a square hole. The observed GEOS predicates illustrate how boundaries differ from polygon interior.

```json
{"point":[4,6],"expected":"hole_boundary"}
```

Use a regular authorized relative JSON file up to 512 bytes. The point contains exactly two integers between −16 and 16. The outer square spans (0, 0) to (12, 12). The hole spans (4, 4) to (8, 8). The accepted expectations are `interior`, `outer_boundary`, `hole_boundary`, `hole`, and `outside`. All values use local Cartesian XY. The tool has a fixed geometry and admits no geometry input, WKT, GeoJSON, or coordinate reference system.

Install the two hash-pinned wheels into a clean Python 3.12 environment using an approved offline wheelhouse. Run with a read-only source, runtime, and fixture mount inside a network-disabled sandbox. Set `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1` for this bounded check.

```sh
$REVIEWED_PYTHON -I -B tools/shapely-polygon-topology/check.py WORKSPACE FIXTURE_JSON
$REVIEWED_PYTHON -I -B scripts/probe_shapely_polygon_topology.py
```

Exit 0 confirms the expectation. Exit 1 reports the observed classification and mismatch. Exit 2 means the checker refused input or could not start the reviewed runtime.

Shapely 2.2.0 is released under BSD-3-Clause, and its wheel bundles GEOS 3.14.1 under LGPL v2.1. The runtime lock pins these components and the reviewed NumPy wheel. [Shapely source and license](https://github.com/shapely/shapely/tree/229c71f7128713b37201f3c77336d32b52467454) · [GEOS source and LGPL notice](https://github.com/libgeos/geos/blob/c389f532d25fe6228861d9b19339f9cb57ca4bdb/COPYING)
