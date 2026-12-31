# XlsxWriter synthetic workbook format check

Check the layout, numeric formatting and literal formula in a generated Excel workbook. The launcher accepts one small UTF-8 JSON fixture with a fixed marker. It creates the workbook in memory using XlsxWriter, then inspects the generated worksheet, shared strings, styles and package relationship XML. The amount cells are verified as numbers. The checker compares each declared expectation and reports the workbook SHA-256 and mismatched fields.

The worksheet is always named `Fixture`. It has bold headings in A1 and B1, one to six amounts in A2 onward, and a generated `SUM` literal in B2. The formula cache contains the fixed placeholder 0. The checker never evaluates the formula or opens an existing workbook. It accepts no arbitrary strings for cell data, formulas, workbook names, images, paths or external links.

```json
{
  "synthetic_fixture": "f1-xlsxwriter-workbook-v1",
  "display": "decimal",
  "amounts": [125, -33, 2400],
  "expected": {
    "amounts": [125, -33, 2400],
    "header_bold": true,
    "number_format": "#,##0.00",
    "formula": "SUM(A2:A4)",
    "formula_cache": "0"
  }
}
```

The `whole` display uses the built-in Excel integer format `0`; `decimal` uses the custom number format shown above. Amounts are integers between −100,000 and 100,000. Exit 0 matches, exit 1 returns a controlled mismatch and exit 2 refuses invalid input or an unavailable sandbox.

```sh
/usr/bin/python3.13 -I -S -B tools/xlsxwriter-synthetic-workbook/check.py \
  --workspace /approved/fixtures --wheels /approved/wheels selected.json
/usr/bin/python3.13 -I -S -B scripts/probe_xlsxwriter_synthetic_workbook.py --wheels /approved/wheels
```

Use the exact official wheel pinned by `requirements.lock` on reviewed Debian CPython 3.13.5 and x86-64 Linux with Bubblewrap and util-linux `prlimit`. The parent only reads the selected fixture and reviewed wheel, stages a private wheel copy, and pipes fixture bytes to a read-only child in a fresh no-network namespace. No workbook file leaves memory. The BSD-2-Clause notice remains in the published wheel. [Official release](https://pypi.org/project/XlsxWriter/3.3.5/) · [Upstream license](https://github.com/jmcnamara/XlsxWriter/blob/2150df837dd62a619ee24eb6555a457a2f974243/LICENSE.txt) · [XlsxWriter workbook options](https://xlsxwriter.readthedocs.io/workbook.html#constructor)
