"""Verify isolated TypeScript semantic checking and ignored external files."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(archive, tool, workspace, content, code, diagnostics):
    source = workspace / "app.ts"
    source.write_text(content, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--archive", str(archive), "--workspace", str(workspace),
         "--entry", source.name],
        capture_output=True, text=True, timeout=20, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, [item["code"] for item in result.get("diagnostics", [])]) != (code, diagnostics):
        raise RuntimeError(f"unexpected tsc verdict: {run.stdout} {run.stderr}")
    if source.read_text(encoding="utf-8") != content or list(workspace.glob("*.js")):
        raise RuntimeError("TypeScript changed or emitted a source fixture")
    return {"exit": run.returncode, **result}


def probe(archive, tool):
    with tempfile.TemporaryDirectory(prefix="f1-tsc-module-") as folder:
        workspace = Path(folder)
        (workspace / "tsconfig.json").write_text(
            '{"compilerOptions":{"noCheck":true},"include":["sidecar.d.ts","app.ts"]}', encoding="utf-8",
        )
        (workspace / "sidecar.d.ts").write_text("declare const undeclaredOutside: number;\n", encoding="utf-8")
        cases = {
            "valid-module": verify(archive, tool, workspace, 'export const retryLimit: number = 3;\nexport const note = "// @ts-nocheck";\n', 0, []),
            "type-drift-despite-nocheck-config": verify(
                archive, tool, workspace, 'export const retryLimit: number = "three";\n', 1, ["TS2322"],
            ),
            "unmounted-ambient-file": verify(
                archive, tool, workspace,
                '/// <reference path="./sidecar.d.ts" />\nexport const retryLimit: number = undeclaredOutside;\n',
                1, ["TS2304"],
            ),
            "file-wide-opt-out-refused": verify(
                archive, tool, workspace, '// @ts-nocheck\nexport const retries: number = "three";\n', 2, [],
            ),
            "leading-trivia-opt-out-refused": verify(
                archive, tool, workspace,
                '\ufeff/* banner */ // @ts-nocheck\nexport const retries: number = "three";\n', 2, [],
            ),
        }
    return {"status": "passed", "cases": cases, "files_unchanged": True, "emitted_files": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/typescript-module-check/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.archive.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
