---
name: pdfminer-table-layout-review
description: Verify the extracted text and glyph coordinates of four known cells in a generated synthetic PDF.
license: MIT
---

1. Use one explicitly authorized small JSON fixture with four different synthetic labels. Choose up to eight uppercase ASCII letters or digits per label, starting with a letter. Label order is top left, top right, bottom left, bottom right.
2. Set the variant to `aligned` for the normal layout, `swap-top` for swapped headers, or `off-grid` for a displaced header. Use the reviewed offline PDFMiner runtime and run `$REVIEWED_PYTHON -I -B tools/pdfminer-table-layout/check.py WORKSPACE FIXTURE_JSON` in a read-only network-disabled sandbox. The checker generates its own one-page PDF in memory.
3. Report the result, text and bounding boxes by cell, and any glyphs outside the grid. Exit 0 confirms a match, exit 1 reports a layout mismatch, and exit 2 refuses unsupported input or runtime.
