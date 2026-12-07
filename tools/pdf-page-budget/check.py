"""Count the pages of one bounded, unencrypted PDF without reading document content."""

import argparse
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import stat


VERSION = "7.2.0"
MAX_BYTES = 1024 * 1024


def bounded_pdf(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("PDF is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a regular PDF up to 1 MiB")
        content = file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES or not content.startswith(b"%PDF-"):
        raise ValueError("expected a bounded PDF document")
    return BytesIO(content)


def page_count(document):
    if version("pypdf") != VERSION:
        raise ValueError("expected the reviewed pypdf runtime")
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        pdf = PdfReader(document, strict=True)
        if pdf.is_encrypted:
            raise ValueError("encrypted PDFs are outside the page-count scope")
        return len(pdf.pages)
    except (PyPdfError, RecursionError) as error:
        raise ValueError("pypdf could not read the page tree") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("file", type=Path)
    parser.add_argument("--max-pages", type=int, required=True)
    args = parser.parse_args()
    if not 1 <= args.max_pages <= 200:
        parser.error("expected a page budget from 1 to 200")
    try:
        count = page_count(bounded_pdf(args.workspace, args.file))
    except (ImportError, OSError, ValueError, MemoryError) as error:
        parser.error(str(error))
    print(json.dumps({"version": VERSION, "pages": count, "max_pages": args.max_pages}, sort_keys=True))
    return int(count > args.max_pages)


if __name__ == "__main__":
    raise SystemExit(main())
