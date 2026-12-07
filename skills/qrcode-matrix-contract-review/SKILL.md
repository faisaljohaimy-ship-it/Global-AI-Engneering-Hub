---
name: qrcode-matrix-contract-review
description: Verify the structure and digest of a fixed synthetic QR code matrix under a pinned encoder.
---

Use `tools/qrcode-matrix-contract/check.py` for a scoped QR matrix audit.
Select only a documented fixture and pass its expected matrix digest over
standard input. Report the dimension and checks for finder patterns, quiet
zone, timing, format and matrix digest.

The contract is limited to the two synthetic module grids. It accepts fixture
identifiers and a digest. QR payload design, camera decoding, image generation
and print verification are outside this check.
