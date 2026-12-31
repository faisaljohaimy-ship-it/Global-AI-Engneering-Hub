---
name: python-name-lint-review
description: Audit an authorized Python file for undefined names and unused imports using Ruff static diagnostics.
---

1. Identify one Python source or stub in the authorized checkout. Use the [reviewed Ruff runtime](../../tools/ruff-python-name-lint/README.md).
2. Run `python3 tools/ruff-python-name-lint/check.py --binary <reviewed-ruff> --workspace <authorized-dir> --entry <relative-file>` with the reviewed Linux sandbox available.
3. Report F401 unused imports and F821 undefined names with locations. The check reports those diagnostics even on lines with inline suppressions. Review any existing suppression before proposing a change.
4. Keep this pass read-only. Exit 0 reports a clean file, exit 1 reports diagnostics, and exit 2 reports an unavailable or out-of-scope check.
