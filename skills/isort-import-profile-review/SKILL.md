---
name: isort-import-profile-review
description: Verify the explicit isort import profile on a bounded synthetic Python fixture without executing its source.
---

1. Use this for an explicit isort import ordering or custom section review. Use a single authorized synthetic Python file of at most 16 KiB. The fixed Black profile separates `gaie_fixture_sdk` into its own section, `foreign_fixture` into third-party, and `fixture_app` into first-party.
2. Prepare the [reviewed wheels and local runtime](../../tools/isort-profile-check/README.md). Run `python3 -I -S -B tools/isort-profile-check/check.py --workspace "$authorized_workspace" --runtime "$reviewed_wheels" fixture.py`.
3. Report whether the fixture matches, the first difference line and the canonical digest. Exit 0 confirms the expected profile, exit 1 reports drift, and exit 2 reports a refused input or unavailable runtime. Treat the result as static profile conformance for the synthetic fixture.
