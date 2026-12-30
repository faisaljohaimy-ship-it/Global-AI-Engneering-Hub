---
name: python-offline-resolution-review
description: Check whether exact Python package pins and their transitive requirements resolve against an authorized local pure-wheel collection.
---

1. Identify an authorized requirements file with exact numeric-version pins and a matching collection of reviewed `py3-none-any` wheels. Use synthetic wheels for tests. Confirm the base Python version used for the check, including when launching from a virtual environment.
2. Run `python3 tools/uv-offline-resolution/check.py --binary <reviewed-uv> --workspace <authorized-dir> --requirements <relative-requirements.in> --wheelhouse <relative-wheel-dir>` with the [pinned executable](../../tools/uv-offline-resolution/README.md).
3. Report resolved pins or the unresolved status. Compare repeated resolutions using the same interpreter and wheel collection. Exit 0 reports a solution, exit 1 reports no solution, and exit 2 indicates invalid input or an unavailable check.
4. Limit conclusions to these artifacts and the active interpreter. The check compiles the pin list without installation, configuration discovery, or source builds.
