"""Compile small synthetic ELF files and check linkage without executing either one."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/python-elf-linkage/check.py"
SOURCE = '''#include <stdio.h>
int main(void) {
    FILE *out = fopen("execution-canary", "w");
    if (out != NULL) fclose(out);
    return 0;
}
'''


def compile_fixture(workspace, cc, filename, *flags):
    subprocess.run([cc, "fixture.c", "-o", filename, *flags], cwd=workspace, check=True, timeout=20)


def run(workspace, filename, machine="EM_X86_64"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--machine", machine,
         "--allow-needed", "libc.so.6", filename],
        cwd=workspace, capture_output=True, text=True, check=False, timeout=10,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="/usr/bin/cc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-static-elf-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        (workspace / "fixture.c").write_text(SOURCE, encoding="utf-8")
        compile_fixture(workspace, args.cc, "expected.elf")
        compile_fixture(workspace, args.cc, "unexpected.elf", "-Wl,--no-as-needed", "-lm", "-Wl,-rpath,/synthetic/fixture")
        match, valid = run(workspace, "expected.elf")
        if match != 0 or valid["needed"] != ["libc.so.6"] or valid["runpaths"]:
            raise SystemExit(f"Unexpected metadata for the expected artifact: {valid}")
        fail, invalid = run(workspace, "unexpected.elf")
        if fail != 1 or invalid["unexpected_libraries"] != ["libm.so.6"] or invalid["unexpected_paths"] != ["/synthetic/fixture"]:
            raise SystemExit(f"The tool missed a declared dependency or search-path difference: {invalid}")
        architecture, wrong = run(workspace, "expected.elf", "EM_AARCH64")
        if architecture != 1 or wrong["machine"] != "EM_X86_64":
            raise SystemExit(f"An incorrect architecture was accepted: {wrong}")
        (workspace / "malformed.elf").write_bytes(b"synthetic non-ELF")
        malformed, bad = run(workspace, "malformed.elf")
        if malformed != 2 or "could not be parsed" not in bad:
            raise SystemExit(f"Malformed input was accepted: {bad}")
        outside, scope = run(workspace, "../out-of-scope.elf")
        if outside != 2 or "approved workspace" not in scope or (workspace / "execution-canary").exists():
            raise SystemExit(f"File or execution boundary failed: {scope}")
        print(json.dumps({"status": "passed", "matching_binary": {"exit": match, **valid},
                          "unexpected_linkage": {"exit": fail, **invalid}, "wrong_architecture": architecture,
                          "malformed_input": malformed, "outside_workspace": outside, "artifact_execution": False},
                         sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
