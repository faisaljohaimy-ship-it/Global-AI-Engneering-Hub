"""Measure page-budget pass and failure with locally generated blank PDFs."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from pypdf import PdfWriter


def write_pdf(path, pages, encrypted=False):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    if encrypted:
        writer.encrypt("synthetic-fixture-password")
    writer.write(path)


def main():
    adapter = Path(__file__).resolve().parent.parent / "tools/pdf-page-budget/check.py"
    with TemporaryDirectory(prefix="gaie-pdf-budget-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        write_pdf(workspace / "two.pdf", 2)
        write_pdf(workspace / "three.pdf", 3)
        write_pdf(workspace / "encrypted.pdf", 1, encrypted=True)
        (workspace / "oversized.pdf").write_bytes(b"%PDF-1.4\n" + b"0" * 1024 * 1024)
        (workspace / "invalid.pdf").write_bytes(b"not a PDF")
        write_pdf(workspace / "../outside.pdf", 1)

        def run(filename):
            result = subprocess.run(
                [sys.executable, "-I", "-B", adapter, workspace, filename, "--max-pages", "2"],
                capture_output=True, check=False, text=True, timeout=8,
                env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            return {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

        cases = {name: run(name + ".pdf") for name in ("two", "three", "encrypted", "oversized", "invalid", "../outside")}

    assert cases["two"] == {"exit": 0, "report": {"pages": 2, "max_pages": 2, "version": "7.2.0"}}, cases
    assert cases["three"] == {"exit": 1, "report": {"pages": 3, "max_pages": 2, "version": "7.2.0"}}, cases
    for name in ("encrypted", "oversized", "invalid", "../outside"):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "7.2.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
