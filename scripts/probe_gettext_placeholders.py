"""Replay Babel PO parsing with a synthetic Arabic plural and placeholder contract."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    tool = Path(__file__).resolve().parent.parent / "tools/gettext-placeholder-check/check.py"
    source = '''msgid "Hello %(name)s"
msgstr "مرحبًا %(name)s"

msgid "%(count)d task"
msgid_plural "%(count)d tasks"
msgstr[0] "المهام %(count)d"
msgstr[1] "المهام %(count)d"
msgstr[2] "المهام %(count)d"
msgstr[3] "المهام %(count)d"
msgstr[4] "المهام %(count)d"
msgstr[5] "المهام %(count)d"
'''
    with TemporaryDirectory(prefix="gaie-gettext-probe-") as folder:
        workspace = Path(folder) / "workspace"
        workspace.mkdir()
        files = {
            "valid": ("valid.po", source),
            "renamed": ("renamed.po", source.replace("مرحبًا %(name)s", "مرحبًا %(someone)s")),
            "missing_form": ("missing-form.po", source.replace('msgstr[5] "المهام %(count)d"\n', "")),
            "duplicate_message": ("duplicate-message.po", source + '\nmsgid "Hello %(name)s"\nmsgstr "هيّا"\n'),
            "duplicate_index": ("duplicate-index.po", source + 'msgstr[5] "ملتبس"\n'),
            "percent_trailing": ("percent-trailing.po", source.replace("مرحبًا %(name)s", "مرحبًا %(name)s 100%")),
            "percent_escaped": ("percent-escaped.po", source.replace("مرحبًا %(name)s", "مرحبًا %(name)s 100%%")),
            "percent_plain": ("percent-plain.po", source + '\nmsgid "Progress 100%"\nmsgstr "اكتمل 100%"\n'),
            "percent_flagged": (
                "percent-flagged.po",
                source + '\n#, python-format\nmsgid "Progress 100%%"\nmsgstr "اكتمل 100%"\n',
            ),
            "skipped_source_scope": ("../outside.po", source),
        }
        cases = {}
        for name, (filename, content) in files.items():
            (workspace / filename).write_text(content, encoding="utf-8")
            process = subprocess.run(
                [sys.executable, "-I", "-B", tool, workspace, filename, "--locale", "ar"],
                env={"HOME": folder, "LANG": "C.UTF-8"}, capture_output=True, check=False, text=True, timeout=8,
            )
            cases[name] = {"exit": process.returncode, "report": json.loads(process.stdout) if process.stdout else None}

    report = cases["valid"]["report"]
    assert cases["valid"]["exit"] == 0 and report["plural_forms"] == 6 and report["messages"] == 2, cases
    assert not report["issues"], cases
    assert cases["renamed"]["exit"] == 1, cases
    assert cases["renamed"]["report"]["issues"] == [{"line": 1, "rule": "named-placeholder-mismatch", "form": 0}], cases
    assert cases["missing_form"]["exit"] == 1, cases
    assert cases["missing_form"]["report"]["issues"] == [{"line": 4, "rule": "missing-plural-form"}], cases
    for name in ("percent_escaped", "percent_plain"):
        assert cases[name]["exit"] == 0 and not cases[name]["report"]["issues"], cases
    for name in ("percent_trailing", "percent_flagged"):
        assert cases[name]["exit"] == 1, cases
        assert [issue["rule"] for issue in cases[name]["report"]["issues"]] == ["invalid-percent-format"], cases
    for name in ("duplicate_message", "duplicate_index", "skipped_source_scope"):
        assert cases[name] == {"exit": 2, "report": None}, cases
    print(json.dumps({"status": "passed", "version": "2.19.0", "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
