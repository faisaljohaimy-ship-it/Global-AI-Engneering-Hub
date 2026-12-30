"""Measure the preserved cells in a plain Rich table without terminal output."""

from hashlib import sha256
from importlib.metadata import version
from io import StringIO
import json
import sys


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate contract key")
        result[key] = value
    return result


def valid_cell(value):
    return (isinstance(value, str) and value and value == value.strip() and "|" not in value
            and value.isprintable() and len(value.encode("utf-8")) <= 256)


def main():
    sys.path[:0] = ["/wheels/" + name for name in sys.argv[1:]]
    from rich import box
    from rich.cells import cell_len
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    release = version("rich")
    if release != "15.0.0":
        raise ValueError("Unexpected Rich version")
    contract = json.load(sys.stdin, object_pairs_hook=unique_object)
    if not isinstance(contract, dict) or set(contract) != {"width", "rows"}:
        raise ValueError("Expected a width and rows of label/value pairs")
    width, rows = contract["width"], contract["rows"]
    if type(width) is not int or not 20 <= width <= 100:
        raise ValueError("Width must be an integer from 20 through 100")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise ValueError("Expected 1 through 12 rows")
    if any(not isinstance(row, list) or len(row) != 2 or any(not valid_cell(cell) for cell in row) for row in rows):
        raise ValueError("Both cells must be bounded printable text without pipes or padding")
    output = StringIO()
    console = Console(
        file=output, force_terminal=False, force_jupyter=False, width=width,
        color_system=None, markup=False, highlight=False, legacy_windows=False,
    )
    table = Table(box=box.ASCII)
    for label in ("Label", "Value"):
        table.add_column(label, no_wrap=True, overflow="crop")
    for label, value in rows:
        table.add_row(Text(label), Text(value))
    console.print(table)
    rendered = output.getvalue()
    if "\x1b" in rendered:
        raise ValueError("Unexpected terminal control sequence")
    lines = rendered.splitlines()
    parsed = [
        [part.strip() for part in line[1:-1].split("|")]
        for line in lines if line.startswith("|") and line.endswith("|")
        and not set(line[1:-1]).issubset({"-", "+"})
    ]
    if len(parsed) != len(rows) + 1 or any(len(row) != 2 for row in parsed):
        raise ValueError("Unexpected plain-table layout")
    headers_complete = parsed[0] == ["Label", "Value"]
    complete = sum(a == b for a, b in zip(rows, parsed[1:], strict=True))
    widest = max(map(cell_len, lines))
    matched = headers_complete and complete == len(rows) and widest <= width
    print(json.dumps({
        "status": "matched" if matched else "layout-mismatch", "version": release,
        "width": width, "observed_width": widest, "rows": len(rows), "complete_rows": complete,
        "headers_complete": headers_complete,
        "render_sha256": sha256(rendered.encode("utf-8")).hexdigest(),
    }))
    return 0 if matched else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, ValueError, RecursionError) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        sys.exit(2)
