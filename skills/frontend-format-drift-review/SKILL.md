---
name: frontend-format-drift-review
description: Check a single CSS, JavaScript, or TypeScript source file for formatting drift with reviewed Biome. Use for an explicit read-only formatter comparison.
---

1. Identify one authorized frontend source file and its formatting contract. This gate uses two-space indentation and LF line endings with the reviewed Biome defaults.
2. Run `python3 tools/biome-format-drift/check.py --binary BIOME --workspace WORKSPACE --source RELATIVE_FILE`. The runner sends only the selected file to Biome in an isolated directory. The input checkout, package scripts, formatter plugins, and project configuration are unavailable.
3. Report exit 0 as a match, exit 1 as format drift, or exit 2 as an unavailable comparison. Record the source revision, language, and Biome version. A successful comparison establishes formatting consistency for the stated style.
4. Repeat the positive and negative CSS and JavaScript cases with `python3 scripts/probe_biome_format_drift.py BIOME`.
