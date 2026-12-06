# Rich table width contract

Supply a JSON contract with a width from 20 through 100 and 1 through 12
synthetic rows of label/value strings. The fixed plain-text table crops cells
instead of wrapping them. It compares the resulting rows to their original
values and measures display-cell width using the pinned Rich runtime.

```sh
python3 -I -B tools/rich-table-width-contract/check.py --wheels "$wheelhouse" --workspace "$fixture_root" --contract table.json
python3 -I -B scripts/probe_rich_table_width.py "$wheelhouse"
```

An intact table exits 0. Detected clipping or a width mismatch exits 1.
Refused inputs or runtime artifacts exit 2. Reports contain counts and the
render digest. The worker does not attach to a terminal, load markup or
highlighting, or expose the cell content in its report.

The qualification pins the MIT-licensed Rich 15.0.0 wheel and its pure-Python
markdown-it-py, mdurl and Pygments dependencies. The worker uses an isolated
network namespace and maps only the selected checked runtime and source.
[Rich release](https://pypi.org/project/rich/15.0.0/)
