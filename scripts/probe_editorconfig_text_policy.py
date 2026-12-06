"""Verify cross-language EditorConfig compliance and fixed config isolation."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


POLICY = """root = true

[*]
end_of_line = lf
insert_final_newline = true
trim_trailing_whitespace = true

[*.ts]
indent_style = space
indent_size = 2

[*.py]
indent_style = space
indent_size = 4
"""


def verify(binary, tool, workspace, entry, contents, expected_exit, expected_findings):
    source = workspace / entry
    source.write_text(contents, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace),
         "--policy", ".editorconfig", "--entry", entry],
        capture_output=True, text=True, timeout=25, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, result.get("findings")) != (expected_exit, expected_findings):
        raise RuntimeError(f"unexpected EditorConfig verdict: {run.stdout} {run.stderr}")
    if source.read_bytes() != contents.encode() or (workspace / ".editorconfig").read_text() != POLICY:
        raise RuntimeError("EditorConfig checker changed its inputs")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-editorconfig-probe-") as folder:
        workspace = Path(folder)
        (workspace / ".editorconfig").write_text(POLICY, encoding="utf-8")
        (workspace / ".editorconfig-checker.json").write_text('{"Exclude":[".*"]}', encoding="utf-8")
        (workspace / "client").mkdir()
        (workspace / "client" / ".editorconfig").write_text(
            "root = true\n\n[*]\ninsert_final_newline = false\ntrim_trailing_whitespace = false\n",
            encoding="utf-8",
        )
        cases = {
            "matching-typescript": verify(binary, tool, workspace, "client/app.ts",
                                          "export function ready() {\n  return true;\n}\n", 0, 0),
            "matching-python": verify(binary, tool, workspace, "app.py", "def ready():\n    return True\n", 0, 0),
            "physical-drift-despite-neighbor-config": verify(
                binary, tool, workspace, "client/app.ts", "export function ready() {\n  return true;  \n}", 1, 2,
            ),
            "inline-suppression-refused": verify(
                binary, tool, workspace, "app.py", "# editorconfig-checker-disable-file\nprint('ready')\n", 2, None,
            ),
            "nested-self-policy-refused": verify(
                binary, tool, workspace, "client/.editorconfig",
                "root = true\n\n[*]\ninsert_final_newline = false",
                2, None,
            ),
        }
        if cases["nested-self-policy-refused"]["reason"] != (
            "a candidate named .editorconfig can override the selected policy"
        ):
            raise RuntimeError("the nested candidate was not refused as a policy file")
        found = [item["message"] for item in cases["physical-drift-despite-neighbor-config"]["diagnostics"]]
        if not any("no final newline" in item for item in found) or "trailing whitespace" not in found:
            raise RuntimeError(f"expected physical whitespace diagnostics: {found}")
    return {"status": "passed", "cases": cases, "files_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/editorconfig-text-policy/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
