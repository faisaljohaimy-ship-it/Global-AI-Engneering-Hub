---
name: editorconfig-text-policy-review
description: Audit one authorized text file against explicitly selected EditorConfig whitespace and line-ending rules without formatting it.
---

1. Confirm the authorized file and the intended `.editorconfig` policy above it in the workspace. Check nested policies separately when those are the intended rules.
2. Use the [reviewed checker](../../tools/editorconfig-text-policy/README.md). Run `python3 tools/editorconfig-text-policy/check.py --binary <reviewed-checker> --workspace <authorized-dir> --policy <relative-.editorconfig> --entry <relative-text-file>`.
3. Report the selected rules' diagnostics with locations. Exit 0 means the checker found no applicable violations, exit 1 reports findings, and exit 2 indicates unsupported or unavailable input.
4. Keep the file read-only. The adapter checks physical text properties and refuses checker-disable directives for this bounded review.
