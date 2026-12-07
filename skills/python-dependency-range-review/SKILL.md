---
name: python-dependency-range-review
description: Verify a synthetic Python package dependency range against one installed release with offline pipdeptree.
license: MIT
---

1. Supply an authorized JSON fixture with `package`, `dependency`, `installed`, `minimum`, and `before`. Use two distinct lowercase package names and stable three-part numeric releases. The range includes `minimum` and excludes `before`.
2. Use the [reviewed pipdeptree runtime](../../tools/pipdeptree-dependency-range/README.md) to check the fixture:

   ```sh
   python3 -I -B tools/pipdeptree-dependency-range/check.py --workspace "$AUTHORIZED_FIXTURES" \
     --runtime "$F1_PIPDEPTREE_WHEELS" contract.json
   ```

3. Report the dependency release and exit status. Exit 0 matches the range, exit 1 reports a version conflict and exit 2 means the input or runtime was refused. The sandbox checks only the generated distribution metadata for this pair.
