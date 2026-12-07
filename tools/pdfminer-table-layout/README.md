# Generated PDF table layout

This checker verifies text placement in a generated two-row, two-column PDF table using actual PDFMiner glyph coordinates. It reports observed text and bounding boxes, mismatching cells, and the number of glyphs outside the grid.

```json
{"labels":["RATE","TAX2","GROSS","NET9"],"variant":"aligned"}
```

The checker accepts one authorized regular UTF-8 JSON fixture up to 512 bytes. Labels are four different strings that start with an uppercase ASCII letter and contain at most eight uppercase ASCII letters or digits. Label order is top left, top right, bottom left, bottom right. Use `swap-top` or `off-grid` to introduce a placement regression. The checker generates its own one-page Courier PDF in memory and passes only those constructed bytes to the parser.

Install the five hash-pinned wheels in a clean offline Python 3.13 environment using a previously reviewed wheelhouse. Mount the runtime and workspace read-only and run the checker in a network-disabled sandbox.

```sh
$REVIEWED_PYTHON -I -B tools/pdfminer-table-layout/check.py WORKSPACE FIXTURE_JSON
$REVIEWED_PYTHON -I -B scripts/probe_pdfminer_table_layout.py
```

Exit 0 confirms the intended arrangement. Exit 1 reports a mismatch. Exit 2 refuses unsupported input or an unavailable reviewed runtime. Coordinates use PDF points from the bottom-left origin.

PDFMiner.six 20260107 is released under MIT. The runtime lock records the exact mandatory wheels and reviewed native closure. [Official release](https://github.com/pdfminer/pdfminer.six/releases/tag/20260107) · [Pinned source and license](https://github.com/pdfminer/pdfminer.six/tree/9e1243c4ad000bf9bbe60e81fc8dde2fccc0ed3b)
