---
name: spdx-attribution-review
description: Review file-level SPDX licensing and copyright attribution in an authorized source export. Use for a REUSE or SPDX attribution check before sharing source.
---

1. Select the authorization-approved source export for the exact release or import revision. Include the source files, license texts, sidecars, and any REUSE metadata relied on by the export.
2. Run the pinned FSFE REUSE linter in a read-only, offline sandbox. The [tool setup](../../tools/fsfe-reuse-attribution/README.md) describes the available Linux runner.
3. Inspect missing attribution, invalid SPDX expressions, and referenced license texts. Confirm publisher rights and commercial-use obligations separately from syntax and coverage. Do not guess a license or author when attribution is unclear.
4. Report the revision inspected, REUSE specification and tool versions, total files checked, and exact findings. Compare against the same source after authorized corrections.
5. Replay the isolated synthetic regression with `python3 scripts/probe_spdx_attribution.py TOOL_INSTALL_ROOT`. Files under test are read as source and are never executed.
