"""Replay fixed JavaScript structural comparisons without executing the source."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/difftastic-js-structure-check/check.py"
BINARY_SHA256 = "bfdc094b9ec7e858bb7d314f9f1b56b9e828ff3025e4cd801fdd52d3b30bff5a"
REVISION = "6201bc988aba1f5fc49cd0799461fba2aed5e0cf"
BASE = b'function greet(name) { return "fixture-label-before" + name; }\n'
LAYOUT = b'function greet(name) {\n  return "fixture-label-before" + name;\n}\n'
CHANGE = b'function greet(name) { return "fixture-label-after" + name; }\n'
BAD = b'function greet(name) { return ( ; }\n'
NO_REPORTED_DIFF = "no-syntax-difference-reported"


def verify(binary, root):
    workspace = root / "fixtures"
    workspace.mkdir()
    before, after = workspace / "before.js", workspace / "after.js"
    cases = {}

    def review(label, code, status, *, directory=workspace, runtime=binary):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(CHECK), "--difft", str(runtime), "--workspace", str(directory)],
            capture_output=True, check=False, timeout=12, env={"PATH": "/usr/bin:/bin"},
        )
        report = json.loads(result.stdout)
        assert not result.stderr and b"fixture-label" not in result.stdout
        assert (result.returncode, report["status"]) == (code, status), (label, report)
        cases[label] = {"exit": result.returncode, **report}
        return report

    def pair(label, left, right, code, status):
        before.write_bytes(left)
        after.write_bytes(right)
        report = review(label, code, status)
        assert before.read_bytes() == left and after.read_bytes() == right, label
        return report

    identical = pair("identical_valid", BASE, BASE, 0, "identical")
    assert identical["changed_chunks"] == 0
    assert pair("layout_only", BASE, LAYOUT, 0, NO_REPORTED_DIFF)["changed_chunks"] == 0
    assert pair("terminal_lf_only", BASE.rstrip(b"\n"), BASE, 0, NO_REPORTED_DIFF)["changed_chunks"] == 0
    return_same_line = b"function f() { return 1; }\n"
    return_next_line = b"function f() { return\n1; }\n"
    reported = pair("return_line_break_has_no_reported_delta", return_same_line, return_next_line, 0,
                    NO_REPORTED_DIFF)
    assert reported["changed_chunks"] == 0
    missing_brace = b"function f() { return 1;\n"
    recovered = pair("recovered_missing_brace_preserves_byte_equality", missing_brace, missing_brace, 0, "identical")
    assert recovered["changed_chunks"] == 0
    changed = pair("changed_string_literal", BASE, CHANGE, 1, "structural-change")
    assert changed["changed_chunks"] == 1 and changed["before_lines"] == changed["after_lines"] == [1]
    assert pair("same_structural_diff_again", BASE, CHANGE, 1, "structural-change") == changed
    unicode = 'const title = "فريق";\n'.encode()
    assert pair("changed_arabic_literal", unicode, 'const title = "فريقان";\n'.encode(), 1,
                "structural-change")["after_lines"] == [1]
    inactive = b'throw new Error("synthetic source must never run");\n'
    inactive_layout = b'throw  new Error( "synthetic source must never run" );\n'
    assert pair("source_is_not_evaluated", inactive, inactive_layout, 0, NO_REPORTED_DIFF)["changed_chunks"] == 0
    for name, left, right in (("invalid_syntax_fallback_refused", BASE, BAD),
                              ("identical_bad_syntax_refused", BAD, BAD),
                              ("bad_syntax_lf_only_refused", BAD.rstrip(b"\n"), BAD)):
        refused = pair(name, left, right, 2, "refused")
        assert refused["reason"] == "Difftastic fell back to line comparison for the JavaScript fixture", (name, refused)
    pair("invalid_utf8_refused", b"\xff", BASE, 2, "refused")
    pair("nul_refused", BASE + b"\0", BASE, 2, "refused")
    pair("source_limit_refused", b" " * 4097, BASE, 2, "refused")
    pair("empty_source_refused", BASE, b"", 2, "refused")
    outside = root / "after.js"
    outside.write_bytes(CHANGE)
    before.write_bytes(BASE)
    after.unlink()
    review("missing_side_refused", 2, "refused")
    after.symlink_to(outside)
    review("source_symlink_refused", 2, "refused")
    after.unlink()
    after.hardlink_to(outside)
    review("source_hardlink_refused", 2, "refused")
    after.unlink()
    os.mkfifo(after)
    review("source_fifo_refused", 2, "refused")
    after.unlink()
    after.write_bytes(BASE)
    assert outside.read_bytes() == CHANGE
    alias = root / "alias"
    alias.symlink_to(workspace, target_is_directory=True)
    review("workspace_symlink_refused", 2, "refused", directory=alias)
    forged = root / "tampered-difft"
    copyfile(binary, forged)
    with forged.open("r+b") as stream:
        stream.seek(-1, os.SEEK_END)
        last = stream.read(1)
        stream.seek(-1, os.SEEK_END)
        stream.write(bytes([last[0] ^ 1]))
    refused = review("same_size_tampering_refused", 2, "refused", runtime=forged)
    assert refused["reason"] == "Difftastic does not match the reviewed archive member"
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("difft", type=Path)
    binary = parser.parse_args().difft.resolve(strict=True)
    with binary.open("rb") as stream:
        assert sha256_stream(stream) == BINARY_SHA256
    with TemporaryDirectory(prefix="f1-difftastic-probe-") as folder:
        cases = verify(binary, Path(folder))
    print(json.dumps({"status": "passed", "binary_sha256": BINARY_SHA256, "version": "0.72.0",
                      "revision": REVISION, "cases": cases}, sort_keys=True))


def sha256_stream(stream):
    digest = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


if __name__ == "__main__":
    main()
