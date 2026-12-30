---
name: python-installation-inventory-review
description: Audit authorized installed Python distribution metadata against an exact package-name and version inventory using pip inspect.
---

1. Confirm one authorized site-packages directory with installed `.dist-info` records and a JSON mapping of expected package names to exact versions.
2. Use the [reviewed pip wheel](../../tools/pip-installation-inventory/README.md) and run `python3 tools/pip-installation-inventory/check.py --wheel <reviewed-pip-wheel> --workspace <authorized-dir> --site <relative-site-directory> --expected <relative-inventory.json>`.
3. Report missing packages, unexpected packages and version changes. Exit 0 means inventory parity, exit 1 reports drift, and exit 2 indicates invalid or unavailable metadata.
4. Keep conclusions to installed name/version metadata. Import behavior and dependency compatibility require separate tests.
