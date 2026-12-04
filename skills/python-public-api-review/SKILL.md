---
name: python-public-api-review
description: Check one Python module for public API breakages between two approved source revisions. Use when reviewing compatibility of Python function signatures and public names.
license: MIT
---

1. Identify the authorized workspace and two revisions of the same `.py` module. Confirm which copy is the baseline. Focus on public definitions declared in the source. Re-exports, runtime-generated names, behavior, and type compatibility need separate checks.
2. In a no-network sandbox with a read-only workspace and a private temporary directory, run the reviewed static analyzer from `tools/griffe-api-compatibility/requirements.lock`:

   ```sh
   "$F1_GRIFFE_PYTHON" -I -B tools/griffe-api-compatibility/check.py \
     --workspace "$AUTHORIZED_WORKSPACE" before/feature.py after/feature.py
   ```

3. Report the JSON findings and exact revisions. Exit 0 means no supported breakage was detected, exit 1 means a supported breakage was detected, and exit 2 means the audit could not complete. Confirm a possible consumer impact separately. The reviewed operation parses static source without loading the target module.
