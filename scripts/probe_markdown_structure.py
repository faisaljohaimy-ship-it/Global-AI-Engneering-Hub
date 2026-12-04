"""Verify Arabic CommonMark inventory and heading-order failures offline."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    adapter = Path(__file__).resolve().parent.parent / "tools/markdown-structure/check.py"
    source = """# دليل

## القسم
[الدليل][guide]
<a href="https://example.invalid/html">HTML</a>

~~~text
[داخل الشيفرة](./ignore.md)
~~~

[guide]: ./guide.md
"""
    with TemporaryDirectory(prefix="gaie-markdown-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        files = {
            "valid": ("valid.md", source, True),
            "skipped": ("skipped.md", source.replace("## القسم", "### القسم"), True),
            "inventory_only": ("inventory.md", source.replace("## القسم", "### القسم"), False),
            "oversized": ("oversized.md", "a" * (64 * 1024 + 1), True),
            "outside": ("../outside.md", source, True),
        }
        cases = {}
        for name, (filename, text, strict) in files.items():
            (workspace / filename).write_text(text, encoding="utf-8")
            args = [sys.executable, "-I", "-B", adapter, workspace, filename]
            if strict:
                args.append("--reject-skipped-levels")
            result = subprocess.run(
                args, capture_output=True, check=False, text=True, timeout=8,
                env={"HOME": folder, "LANG": "C.UTF-8"},
            )
            cases[name] = {"exit": result.returncode, "report": json.loads(result.stdout) if result.stdout else None}

    expected = [
        {"level": 1, "line": 1, "source": "دليل"},
        {"level": 2, "line": 3, "source": "القسم"},
    ]
    report = cases["valid"]["report"]
    assert cases["valid"]["exit"] == 0 and report["headings"] == expected, cases
    assert report["links"] == [{"line": 4, "target": "./guide.md"}], cases
    assert not report["heading_jumps"], cases
    assert cases["skipped"]["exit"] == 1, cases
    assert cases["skipped"]["report"]["heading_jumps"] == [{"line": 3, "from": 1, "to": 3}], cases
    assert cases["inventory_only"] == {"exit": 0, "report": cases["skipped"]["report"]}, cases
    assert cases["oversized"] == cases["outside"] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "4.3.0", "cases": cases}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
