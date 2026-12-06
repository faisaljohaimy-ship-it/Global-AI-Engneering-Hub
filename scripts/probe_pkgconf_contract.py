"""Verify matching .pc metadata, version drift and unsatisfied private requirements."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


PACKAGE = """Name: f1-app
Description: Authorized synthetic application library
Version: 1.2.3
Requires: f1-core >= 2.0.0
Requires.private: f1-private >= 1.0.0
"""
CONTRACT = {
    "package": "f1-app", "version": "1.2.3",
    "requires": ["f1-core >= 2.0.0"], "requires_private": ["f1-private >= 1.0.0"],
}


def verify(binary, tool, workspace, code, status):
    run = subprocess.run(
        [sys.executable, "-B", str(tool), "--binary", str(binary), "--workspace", str(workspace),
         "--directory", "pc", "--contract", "contract.json"],
        capture_output=True, text=True, timeout=20, check=False,
    )
    result = json.loads(run.stdout)
    if (run.returncode, result["status"]) != (code, status):
        raise RuntimeError(f"unexpected pkgconf verdict: {run.stdout} {run.stderr}")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-pkgconf-contract-") as folder:
        workspace = Path(folder)
        pc = workspace / "pc"
        pc.mkdir()
        (pc / "f1-app.pc").write_text(PACKAGE, encoding="utf-8")
        (pc / "f1-core.pc").write_text("Name: f1-core\nDescription: Core fixture\nVersion: 2.0.0\n", encoding="utf-8")
        private = pc / "f1-private.pc"
        private_text = "Name: f1-private\nDescription: Private fixture\nVersion: 1.0.0\n"
        private.write_text(private_text, encoding="utf-8")
        spec = workspace / "contract.json"
        spec.write_text(json.dumps(CONTRACT), encoding="utf-8")
        metadata = {path: path.read_bytes() for path in pc.glob("*.pc")}
        cases = {"exact-metadata": verify(binary, tool, workspace, 0, "passed")}
        if cases["exact-metadata"]["observed"] != CONTRACT:
            raise RuntimeError("unexpected public or private requirement")
        spec.write_text(json.dumps({**CONTRACT, "version": "1.2.2"}), encoding="utf-8")
        cases["version-drift"] = verify(binary, tool, workspace, 1, "metadata-findings")
        spec.write_text(json.dumps(CONTRACT), encoding="utf-8")
        private.write_text(private_text.replace("1.0.0", "0.9.0"), encoding="utf-8")
        cases["unsatisfied-private-requirement"] = verify(binary, tool, workspace, 1, "requirements-unavailable")
        private.write_text(private_text, encoding="utf-8")
        private.write_text(private_text + "\0", encoding="utf-8")
        cases["nul-byte-refused"] = verify(binary, tool, workspace, 2, "unavailable")
        if "must not contain NUL" not in cases["nul-byte-refused"].get("reason", ""):
            raise RuntimeError("NUL metadata was not rejected during preflight")
        private.write_text(private_text, encoding="utf-8")
        outside = workspace / "outside.pc"
        outside.write_text(private_text, encoding="utf-8")
        (pc / "escape.pc").symlink_to(outside)
        cases["metadata-link-refused"] = verify(binary, tool, workspace, 2, "unavailable")
        cases["metadata-link-refused"].pop("reason", None)
        if any(path.read_bytes() != original for path, original in metadata.items()):
            raise RuntimeError("pkgconf changed the authorized metadata files")
    return {"status": "passed", "cases": cases, "files_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/pkgconf-contract/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
