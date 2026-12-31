"""Prove reference-type compatibility and parsing refusals without running Wasm."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


EXTERNREF = bytes.fromhex("0061736d01000000 01050160016f00 03020100 0a040102000b")
I32 = bytes.fromhex("0061736d01000000 01050160017f00 03020100 0a040102000b")


def verdict(runtime, tool, workspace, module, profile, expected_exit, expected_status):
    result = subprocess.run(
        [sys.executable, "-B", str(tool), "--runtime", str(runtime), "--workspace", str(workspace),
         "--module", module, "--profile", profile],
        capture_output=True, text=True, timeout=18, check=False,
    )
    receipt = json.loads(result.stdout)
    if (result.returncode, receipt.get("status")) != (expected_exit, expected_status):
        raise RuntimeError(f"unexpected Wasm verdict: {result.stdout} {result.stderr}")
    return {"exit": result.returncode, **receipt}


def probe(runtime, tool):
    with tempfile.TemporaryDirectory(prefix="f1-wasm-proof-") as folder:
        base = Path(folder)
        workspace = base / "workspace"
        workspace.mkdir()
        fixtures = {
            "reference.wasm": EXTERNREF,
            "i32.wasm": I32,
            "truncated.wasm": EXTERNREF[:-1],
        }
        for name, content in fixtures.items():
            (workspace / name).write_bytes(content)
        (base / "out-of-scope.wasm").write_bytes(I32)
        cases = {
            "externref-allowed": verdict(runtime, tool, workspace, "reference.wasm",
                                         "allow-reference-types", 0, "accepted"),
            "externref-forbidden": verdict(runtime, tool, workspace, "reference.wasm",
                                           "forbid-reference-types", 1, "rejected"),
            "i32-without-reference-types": verdict(runtime, tool, workspace, "i32.wasm",
                                                   "forbid-reference-types", 0, "accepted"),
            "truncated-binary-rejected": verdict(runtime, tool, workspace, "truncated.wasm",
                                                 "allow-reference-types", 1, "rejected"),
            "out-of-scope-file-refused": verdict(runtime, tool, workspace, "../out-of-scope.wasm",
                                                 "allow-reference-types", 2, "unavailable"),
        }
        if not any("param type" in item for item in cases["externref-forbidden"]["diagnostics"]):
            raise RuntimeError("expected reference parameter rejection")
        if not any("section" in item or "end opcode" in item
                   for item in cases["truncated-binary-rejected"]["diagnostics"]):
            raise RuntimeError("expected malformed-section rejection")
        if any((workspace / name).read_bytes() != content for name, content in fixtures.items()):
            raise RuntimeError("validator modified a fixture")
    return {"status": "passed", "cases": cases, "fixtures_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/wasm-feature-profile/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.runtime.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
