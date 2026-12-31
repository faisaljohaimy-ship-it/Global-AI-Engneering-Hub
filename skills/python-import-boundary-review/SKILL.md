---
name: python-import-boundary-review
description: Check whether one Python package obeys its intended layer order using static Import Linter analysis. Use for an explicit audit of Python import boundaries, including indirect upward dependencies.
license: MIT
---

1. Identify the authorized workspace, the source directory containing the top-level package, the package name, and the intended top-to-bottom ordering of at least two modules. Confirm the order with the owner or an existing architecture contract.
2. Use the reviewed Python 3.12 environment from `tools/python-import-boundary/requirements.lock`. Call the wrapper without network, with the workspace read-only and a private temporary directory. It copies bounded Python source and supplies only an explicit layer contract, so repository-owned configuration and package initialization are outside the execution path.

   ```sh
   "$F1_IMPORT_PYTHON" -I -B tools/python-import-boundary/check.py \
     --workspace "$AUTHORIZED_WORKSPACE" --source-root src \
     --package sample --layers application domain
   ```

3. Report whether the contract stayed intact. For a broken contract, cite the dependency path and line numbers. Report parser, timeout and setup errors separately. Dynamic or runtime imports and general security analysis require separate verification.
