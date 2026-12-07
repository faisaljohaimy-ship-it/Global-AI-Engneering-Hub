"""Verify text and bounding boxes in a generated four-cell PDF layout."""

import argparse
from collections import defaultdict
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat


PINS = {
    "pdfminer.six": "20260107",
    "charset-normalizer": "3.5.3",
    "cryptography": "51.0.1",
    "cffi": "2.1.1",
    "pycparser": "3.12",
}
INPUT_LIMIT = 512
LABEL = re.compile(r"[A-Z][A-Z0-9]{0,7}")
CELLS = {
    "top_left": (20, 90, 150, 160),
    "top_right": (150, 90, 280, 160),
    "bottom_left": (20, 20, 150, 90),
    "bottom_right": (150, 20, 280, 90),
}
POSITIONS = [(40, 118), (170, 118), (40, 48), (170, 48)]


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_fixture(workspace, path):
    if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
        raise ValueError("expected a relative JSON fixture under the authorized workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for name in path.parts[:-1]:
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        file_flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        with os.fdopen(os.open(path.name, file_flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > INPUT_LIMIT:
                raise ValueError("expected one regular single-link JSON fixture up to 512 bytes")
            data = source.read(INPUT_LIMIT + 1)
    finally:
        os.close(directory)
    if len(data) > INPUT_LIMIT:
        raise ValueError("fixture grew beyond its byte limit")
    return json.loads(data.decode("utf-8"), object_pairs_hook=distinct_keys)


def validate(fixture):
    if not isinstance(fixture, dict) or set(fixture) != {"labels", "variant"}:
        raise ValueError("expected labels and a controlled synthetic variant")
    labels = fixture["labels"]
    variant = fixture["variant"]
    if (not isinstance(labels, list) or len(labels) != len(CELLS)
            or any(not isinstance(label, str) or LABEL.fullmatch(label) is None for label in labels)
            or len(set(labels)) != len(CELLS)):
        raise ValueError("expected four unique short uppercase ASCII labels")
    if variant not in ("aligned", "swap-top", "off-grid"):
        raise ValueError("unknown synthetic layout variant")
    return labels, variant


def generate_pdf(labels, variant):
    positions = POSITIONS.copy()
    if variant == "swap-top":
        positions[0], positions[1] = positions[1], positions[0]
    elif variant == "off-grid":
        positions[0] = (40, 166)
    commands = ["20 20 260 140 re S", "150 20 m 150 160 l S", "20 90 m 280 90 l S"]
    for (x, y), label in zip(positions, labels, strict=True):
        commands.append(f"BT /F1 12 Tf 1 0 0 1 {x} {y} Tm ({label}) Tj ET")
    stream = "\n".join(commands).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 180] "
         b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"),
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer\n<< /Root 1 0 R /Size {len(objects) + 1} >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(pdf)


def contained(bbox, region):
    x0, y0, x1, y1 = bbox
    left, bottom, right, top = region
    return left <= x0 < x1 <= right and bottom <= y0 < y1 <= top


def read_cells(pdf):
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTChar, LTContainer

    def glyphs(element):
        if isinstance(element, LTChar):
            yield element
        elif isinstance(element, LTContainer):
            for child in element:
                yield from glyphs(child)

    pages = list(extract_pages(BytesIO(pdf)))
    if len(pages) != 1 or tuple(pages[0].bbox) != (0, 0, 300, 180):
        raise ValueError("generated PDF did not yield the expected page geometry")
    grouped = defaultdict(list)
    outside = 0
    for glyph in glyphs(pages[0]):
        cell = next((name for name, region in CELLS.items() if contained(glyph.bbox, region)), None)
        if cell is None:
            outside += 1
        else:
            grouped[cell].append(glyph)
    cells = {}
    for name in CELLS:
        chars = sorted(grouped[name], key=lambda char: (-char.y0, char.x0))
        cells[name] = {
            "text": "".join(char.get_text() for char in chars),
            "bbox": [round(value, 3) for value in (
                min(char.x0 for char in chars), min(char.y0 for char in chars),
                max(char.x1 for char in chars), max(char.y1 for char in chars),
            )] if chars else None,
        }
    return cells, outside


def evaluate(labels, variant):
    if any(version(name) != expected for name, expected in PINS.items()):
        raise ValueError("expected the reviewed PDFMiner runtime and dependencies")
    cells, outside = read_cells(generate_pdf(labels, variant))
    differences = [name for name, label in zip(CELLS, labels, strict=True) if cells[name]["text"] != label]
    matched = not differences and not outside
    return int(not matched), {
        "status": "matched" if matched else "layout-mismatch",
        "version": PINS["pdfminer.six"], "cells": cells, "different_cells": differences,
        "outside_glyphs": outside,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(*validate(read_fixture(args.workspace, args.fixture)))
    except (ImportError, OSError, RecursionError, ValueError):
        parser.exit(2, "Invalid scoped PDF layout fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
