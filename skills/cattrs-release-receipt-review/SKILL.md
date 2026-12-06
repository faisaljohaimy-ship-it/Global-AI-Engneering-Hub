---
name: cattrs-release-receipt-review
description: Check the shape of an explicitly supplied synthetic release receipt with fixed Python dataclasses and pinned cattrs wheels.
---

Use `python3 -B tools/cattrs-release-receipt/check.py --input FIXTURE --wheels WHEELHOUSE` for one synthetic JSON receipt and the pre-reviewed wheel closure. The checker runs without network or host writes in the Governor and returns a verdict, counts, and digests.

Treat a valid result as a shape check. Use the existing release workflow to authenticate evidence and authorize publication. Report a refused run when the approved runtime, wheels, or sandbox are unavailable.
