"""Create and check one fixed XlsxWriter workbook layout without a spreadsheet evaluator."""

from datetime import datetime
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import re
import socket
import sys
from xml.etree import ElementTree
from zipfile import ZipFile


VERSION = "3.3.5"
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
FORMATS = {"whole": "0", "decimal": "#,##0.00"}
BUILT_IN_FORMATS = {"1": "0"}
MEMBERS = {
    "[Content_Types].xml", "_rels/.rels", "docProps/app.xml", "docProps/core.xml",
    "xl/_rels/workbook.xml.rels", "xl/sharedStrings.xml", "xl/styles.xml",
    "xl/theme/theme1.xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml",
}


def distinct_pairs(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate JSON fixture member")
    return result


def numbers(items):
    return (isinstance(items, list) and 1 <= len(items) <= 6
            and all(type(value) is int and -100_000 <= value <= 100_000 for value in items))


def validate_fixture(data):
    fixture = json.loads(data.decode("utf-8"), object_pairs_hook=distinct_pairs)
    if (not isinstance(fixture, dict) or set(fixture) != {"synthetic_fixture", "display", "amounts", "expected"}
            or fixture["synthetic_fixture"] != "f1-xlsxwriter-workbook-v1"
            or not isinstance(fixture["display"], str) or fixture["display"] not in FORMATS
            or not numbers(fixture["amounts"])):
        raise ValueError("Expected the marked bounded workbook fixture")

    expected = fixture["expected"]
    if (not isinstance(expected, dict)
            or set(expected) != {"header_bold", "number_format", "formula", "formula_cache", "amounts"}
            or type(expected["header_bold"]) is not bool
            or expected["number_format"] not in tuple(FORMATS.values())
            or not isinstance(expected["formula"], str) or not re.fullmatch(r"SUM\(A2:A[2-7]\)", expected["formula"])
            or expected["formula_cache"] != "0" or not numbers(expected["amounts"])):
        raise ValueError("Expected a bounded workbook verdict")
    return fixture


def create_workbook(Workbook, amounts, number_format):
    output = BytesIO()
    options = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with Workbook(output, options) as workbook:
        workbook.set_properties({"created": datetime(2000, 1, 1)})
        worksheet = workbook.add_worksheet("Fixture")
        header = workbook.add_format({"bold": True})
        display = workbook.add_format({"num_format": number_format})
        worksheet.write_string("A1", "Amount", header)
        worksheet.write_string("B1", "Total", header)
        for row, value in enumerate(amounts, start=1):
            worksheet.write_number(row, 0, value, display)
        worksheet.write_formula("B2", f"=SUM(A2:A{len(amounts) + 1})", None, 0)
    return output.getvalue()


def workbook_xml(data):
    if len(data) > 24 * 1024:
        raise ValueError("Generated workbook exceeds its byte bound")
    with ZipFile(BytesIO(data)) as package:
        members = package.namelist()
        if set(members) != MEMBERS or len(members) != len(MEMBERS):
            raise ValueError("Generated workbook contains unexpected package members")
        if any(node.get("TargetMode") == "External" for name in members if name.endswith(".rels")
               for node in ElementTree.fromstring(package.read(name))):
            raise ValueError("Generated workbook contains an external relationship")
        return tuple(ElementTree.fromstring(package.read(name)) for name in (
            "xl/workbook.xml", "xl/sharedStrings.xml", "xl/styles.xml", "xl/worksheets/sheet1.xml",
        ))


def actual_workbook(data, amount_count):
    book, shared, styles, sheet = workbook_xml(data)
    names = [node.get("name") for node in book.findall("./s:sheets/s:sheet", NS)]
    strings = [item.findtext("s:t", namespaces=NS) for item in shared.findall("s:si", NS)]
    cells = {node.get("r"): node for node in sheet.findall("./s:sheetData/s:row/s:c", NS)}
    numeric_addresses = [f"A{index}" for index in range(2, amount_count + 2)]
    formats = styles.findall("./s:cellXfs/s:xf", NS)
    fonts = styles.findall("./s:fonts/s:font", NS)
    custom_formats = {node.get("numFmtId"): node.get("formatCode")
                      for node in styles.findall("./s:numFmts/s:numFmt", NS)}
    known_cells = {"A1", "B1", "B2", *numeric_addresses}
    if names != ["Fixture"] or set(cells) != known_cells:
        raise ValueError("Generated workbook does not use the fixed layout")

    headers = [cells["A1"], cells["B1"]]
    if (any(header.get("t") != "s" for header in headers)
            or [strings[int(header.findtext("s:v", namespaces=NS))] for header in headers] != ["Amount", "Total"]):
        raise ValueError("Generated workbook is missing the fixed text headers")
    numeric = [cells[address] for address in numeric_addresses]
    if any(cell.get("t") not in (None, "n") or cell.find("s:f", NS) is not None for cell in numeric):
        raise ValueError("Numeric input did not produce plain numeric cells")
    number_format_ids = {formats[int(cell.get("s", "0"))].get("numFmtId") for cell in numeric}
    if len(number_format_ids) != 1:
        raise ValueError("Expected a single formatting style on all amount cells")
    format_id = next(iter(number_format_ids))
    number_format = custom_formats.get(format_id, BUILT_IN_FORMATS.get(format_id))
    if number_format is None:
        raise ValueError("Generated workbook has an unknown number format")
    header_bold = all(
        fonts[int(formats[int(header.get("s", "0"))].get("fontId", "0"))].find("s:b", NS) is not None
        for header in headers
    )
    formula_nodes = sheet.findall(".//s:f", NS)
    summary = cells["B2"]
    if len(formula_nodes) != 1 or summary.find("s:f", NS) is None:
        raise ValueError("Expected one literal formula cell at B2")
    return {
        "amounts": [int(cell.findtext("s:v", namespaces=NS)) for cell in numeric],
        "header_bold": header_bold,
        "number_format": number_format,
        "formula": summary.findtext("s:f", namespaces=NS),
        "formula_cache": summary.findtext("s:v", namespaces=NS),
    }


def evaluate(data):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected an isolated network namespace with loopback only")
    fixture = validate_fixture(data)
    sys.path.insert(0, sys.argv[1])
    from xlsxwriter import Workbook

    if version("XlsxWriter") != VERSION:
        raise RuntimeError("Unexpected XlsxWriter wheel version")
    workbook = create_workbook(Workbook, fixture["amounts"], FORMATS[fixture["display"]])
    actual = actual_workbook(workbook, len(fixture["amounts"]))
    mismatched = sorted(key for key, expected in fixture["expected"].items() if expected != actual[key])
    return (1 if mismatched else 0), {
        "status": "mismatch" if mismatched else "matched",
        "xlsxwriter": VERSION,
        "network_interfaces": ["lo"],
        "workbook_sha256": sha256(workbook).hexdigest(),
        "actual": actual,
        "mismatched_fields": mismatched,
    }


def main():
    try:
        code, report = evaluate(sys.stdin.buffer.read(2049))
    except (ValueError, RecursionError):
        code, report = 2, {"status": "refused", "reason": "Expected a marked bounded workbook fixture or deliverable"}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
