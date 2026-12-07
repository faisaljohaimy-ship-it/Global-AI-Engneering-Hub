"""Qualify static Actionlint workflow checks without executing workflow steps."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ADAPTER = Path(__file__).resolve().parents[1] / "tools/actionlint-workflow-validation/check.py"
WORKFLOW = """name: Synthetic static fixture
on: [push]
jobs:
  smoke:
    runs-on: ubuntu-latest
    steps:
      - name: WORKFLOW_MUST_NOT_EXECUTE
        run: exit 77
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("actionlint", type=Path)
    runtime = parser.parse_args().actionlint.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-actionlint-proof-") as folder:
        root = Path(folder)
        workspace = root / "selected"
        workspace.mkdir()
        (workspace / "valid.yml").write_text(WORKFLOW, encoding="utf-8")
        (workspace / "unknown-job.yml").write_text(
            WORKFLOW.replace("    runs-on:", "    needs: [missing_fixture_job]\n    runs-on:"), encoding="utf-8",
        )
        (workspace / "expression.yml").write_text(
            WORKFLOW.replace("        run:", "        if: ${{ foo.bad }}\n        run:"), encoding="utf-8",
        )
        (workspace / "runner.yml").write_text(
            WORKFLOW.replace("runs-on: ubuntu-latest", "runs-on: 42"), encoding="utf-8",
        )
        (workspace / "start-marker.yml").write_text("\ufeff# fixture header\n--- # one document\n" + WORKFLOW, encoding="utf-8")
        (workspace / "end-marker.yml").write_text(WORKFLOW + "... # end\n# trailing comment\n\n", encoding="utf-8")
        (workspace / "scalar-markers.yml").write_text(
            WORKFLOW.replace("        run: exit 77\n", "        run: |\n          ---\n          ...\n"), encoding="utf-8",
        )
        (workspace / "multi-document.yml").write_text(WORKFLOW + "---\nmalformed: [\n", encoding="utf-8")
        (workspace / "trailing-content.yml").write_text(WORKFLOW + "...\nmalformed: [\n", encoding="utf-8")
        (workspace / "late-directive.yml").write_text(WORKFLOW + "%YAML 1.1\n", encoding="utf-8")
        (workspace / "inline-trailing-content.yml").write_text(WORKFLOW + "... malformed\n", encoding="utf-8")
        (workspace / "interior-bom.yml").write_text(WORKFLOW + "\ufeff---\nmalformed: [\n", encoding="utf-8")
        (workspace / "crlf-duplicate.yml").write_bytes(
            WORKFLOW.replace("\n", "\r\n").encode("utf-8") + b"---\r\nmalformed: [\r\n",
        )
        (workspace / "oversize.yml").write_bytes(b" " * (128 * 1024 + 1))
        outside = root / "outside.yml"
        outside.write_text(WORKFLOW, encoding="utf-8")
        (workspace / "linked.yml").symlink_to(outside)
        wrong = root / "wrong-executable"
        wrong.write_bytes(b"synthetic unreviewed tool")
        original = {p.name: p.read_bytes() for p in workspace.iterdir() if not p.is_symlink()}

        def run(file, binary=runtime):
            result = subprocess.run(
                [sys.executable, "-I", "-B", ADAPTER, "--workspace", workspace, "--actionlint", binary, file],
                cwd=workspace, env={"HOME": folder, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                capture_output=True, check=False, text=True, timeout=20,
            )
            assert not result.stderr and folder not in result.stdout
            for raw in ("WORKFLOW_MUST_NOT_EXECUTE", "exit 77", "missing_fixture_job", "foo.bad", "ubuntu-latest"):
                assert raw not in result.stdout
            return {"exit": result.returncode, **json.loads(result.stdout)}

        cases = {
            "valid-workflow": run("valid.yml"),
            "unknown-job": run("unknown-job.yml"),
            "undefined-expression": run("expression.yml"),
            "invalid-runner-label": run("runner.yml"),
            "leading-bom-and-start-marker": run("start-marker.yml"),
            "end-marker-and-comment": run("end-marker.yml"),
            "markers-in-indented-scalar": run("scalar-markers.yml"),
            "multiple-documents": run("multi-document.yml"),
            "content-after-end-marker": run("trailing-content.yml"),
            "late-yaml-directive": run("late-directive.yml"),
            "inline-content-after-end-marker": run("inline-trailing-content.yml"),
            "interior-bom": run("interior-bom.yml"),
            "crlf-multiple-documents": run("crlf-duplicate.yml"),
            "oversize": run("oversize.yml"),
            "outside": run("../outside.yml"),
            "linked": run("linked.yml"),
            "wrong-executable": run("valid.yml", wrong),
        }
        unchanged = original == {p.name: p.read_bytes() for p in workspace.iterdir() if not p.is_symlink()}
        unchanged = unchanged and (workspace / "linked.yml").readlink() == outside
    assert unchanged
    for name in ("valid-workflow", "leading-bom-and-start-marker", "end-marker-and-comment", "markers-in-indented-scalar"):
        assert cases[name] == {
            "exit": 0, "status": "passed", "version": "1.7.12", "diagnostic_count": 0, "diagnostics": [],
        }, cases
    for name in (
        "multiple-documents", "content-after-end-marker", "inline-content-after-end-marker",
        "interior-bom", "crlf-multiple-documents", "late-yaml-directive",
    ):
        assert cases[name] == {"exit": 2, "status": "refused", "reason": "expected one YAML document"}, cases
    for name, code, line, column in (
        ("unknown-job", "job-needs", 4, 3),
        ("undefined-expression", "expression", 8, 17),
        ("invalid-runner-label", "runner-label", 5, 14),
    ):
        assert cases[name]["exit"] == 1 and cases[name]["diagnostics"] == [
            {"code": code, "line": line, "column": column},
        ], cases
    for name in ("oversize", "outside", "linked", "wrong-executable"):
        assert cases[name]["exit"] == 2 and cases[name]["status"] == "refused", cases
    print(json.dumps({"status": "passed", "input_unchanged": unchanged, "cases": cases}, indent=2))


if __name__ == "__main__":
    main()
