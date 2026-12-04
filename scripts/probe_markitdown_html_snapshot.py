"""Accept an RTL HTML snapshot and detect empty and invalid input."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


SYNTHETIC = """<!doctype html><html lang="ar" dir="rtl"><head><title>دليل</title></head>
<body><h1>دليل التركيب</h1>
<p>اقرأ خطوات التركيب.</p><ul><li>شغّل الفحص</li><li>راجع النتيجة</li></ul>
<p><a href="https://example.invalid/remote-reference">مرجع تجريبي</a></p>
<img src="https://example.invalid/remote-image" alt="صورة تجريبية">
<script>throw new Error('SCRIPT_SENTINEL');</script><style>STYLE_SENTINEL</style>
</body></html>"""
EMPTY = "<!doctype html><html><body><script>SCRIPT_SENTINEL</script><style>STYLE_SENTINEL</style></body></html>"


def main():
    install = Path(sys.argv[1])
    tool = Path(__file__).resolve().parents[1] / "tools/markitdown-html-snapshot/check.py"
    cases = (
        ("arabic_snapshot", SYNTHETIC.encode(), 0),
        ("empty_after_omission", EMPTY.encode(), 1),
        ("invalid_utf8", b"\xff<html>", 2),
    )
    results = {}
    with TemporaryDirectory(prefix="f1-markitdown-check-") as directory:
        workspace = Path(directory)

        def invoke(runtime, source):
            (workspace / "fixture.html").write_bytes(source)
            result = subprocess.run(
                [sys.executable, str(tool), "--tool-root", str(runtime), "--workspace", directory,
                 "--source", "fixture.html"],
                capture_output=True, text=True, check=False, timeout=30,
            )
            return result.returncode, json.loads(result.stdout)

        for name, source, expected in cases:
            code, report = invoke(install, source)
            assert code == expected, report
            results[name] = {"exit": code, **report}

        tampered = workspace / "tampered-install"
        shutil.copytree(install, tampered)
        dependency = tampered / "beautifulsoup4-4.15.0-py3-none-any.whl"
        original = dependency.read_bytes()
        dependency.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        code, report = invoke(tampered, SYNTHETIC.encode())
        assert code == 2 and report["reason"] == f"bundle artifact does not match reviewed bytes: {dependency.name}"
        results["tampered_dependency_wheel"] = {"exit": code, **report}

        dependency.write_bytes(original)
        startup = tampered / "extra.pth"
        startup.write_text("import deliberately_unused_pth_fixture\n", encoding="utf-8")
        code, report = invoke(tampered, SYNTHETIC.encode())
        assert code == 2 and report["reason"] == "bundle does not contain exactly the reviewed artifact names"
        results["extra_pth"] = {"exit": code, **report}

        startup.unlink()
        dependency.unlink()
        dependency.symlink_to(install.resolve() / dependency.name)
        code, report = invoke(tampered, SYNTHETIC.encode())
        assert code == 2 and dependency.name in report["reason"]
        results["dependency_symlink"] = {"exit": code, **report}
    markdown = results["arabic_snapshot"]["markdown"]
    assert all(item in markdown for item in ("# دليل التركيب", "اقرأ خطوات التركيب.", "شغّل الفحص",
                                            "راجع النتيجة", "مرجع تجريبي")), markdown
    assert all(item not in markdown for item in ("SCRIPT_SENTINEL", "STYLE_SENTINEL",
                                                 "example.invalid", "![", "<script")), markdown
    assert results["empty_after_omission"]["markdown"] == ""
    assert results["invalid_utf8"]["reason"] == "HTML source must be UTF-8"
    print(json.dumps({"status": "passed", "cases": results, "runtime": "HTML converter only"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
