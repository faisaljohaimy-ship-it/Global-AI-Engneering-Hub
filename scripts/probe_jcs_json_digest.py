"""Replay RFC 8785 digest, numeric-domain and local-scope controls."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/jcs-json-digest/check.py"
WEIRD_KEYS = b'{ "zero": -0.0, "\\ue000":"bmp","\\ud800\\udc00":"astral"}'
WEIRD_EQUIVALENT = b'{"\\ud800\\udc00": "astral", "zero":0,"\\ue000": "bmp"}'
WEIRD_CANONICAL = '{"zero":0,"\U00010000":"astral","\ue000":"bmp"}'.encode("utf-8")
CONTROL = b'{"safe":9007199254740991,"decimal":1.25}'
CONTROL_CANONICAL = b'{"decimal":1.25,"safe":9007199254740991}'


def invoke(workspace, filename, wheel, expected=None):
    args = [sys.executable, "-I", "-B", str(CHECK), "--workspace", str(workspace),
            "--fixture", filename, "--wheel", str(wheel)]
    if expected is not None:
        args.extend(["--expected-sha256", expected])
    process = subprocess.run(args, capture_output=True, check=False, text=True, timeout=10)
    assert not process.stderr, process.stderr
    return {"exit": process.returncode, **json.loads(process.stdout)}


def probe(wheel):
    expected = sha256(WEIRD_CANONICAL).hexdigest()
    control = sha256(CONTROL_CANONICAL).hexdigest()
    with TemporaryDirectory(prefix="f1-jcs-probe-") as directory:
        root = Path(directory)
        workspace = root / "fixtures"
        workspace.mkdir()
        inputs = {
            "unicode.json": WEIRD_KEYS,
            "equivalent.json": WEIRD_EQUIVALENT,
            "safe-number.json": CONTROL,
            "null.json": b"null\n",
            "duplicate.json": b'{"p":1,"p":2}',
            "escape-duplicate.json": b'{"p":1,"\\u0070":2}',
            "nonfinite.json": b'{"x": NaN}',
            "overflow.json": b'{"x":1e400}',
            "underflow.json": b'{"x":-1e-999}',
            "unsafe-int.json": b'{"x":9007199254740992}',
            "unsafe-decimal.json": b'{"x":9007199254740992.0}',
            "invalid-surrogate.json": b'{"x":"\\ud800"}',
            "invalid-utf8.json": b'{"x":"\xff"}',
            "too-deep.json": b"[" * 33 + b"0" + b"]" * 33,
            "too-large.json": b" " * (16 * 1024 + 1),
        }
        for name, raw in inputs.items():
            (workspace / name).write_bytes(raw)
        outside = root / "outside.json"
        outside.write_bytes(CONTROL)
        (workspace / "link.json").symlink_to(outside)
        (workspace / "linked-parent").symlink_to(root, target_is_directory=True)
        os.link(outside, workspace / "hardlink.json")
        wrong_wheel = root / "bad.whl"
        wrong_wheel.write_bytes(b"0" * wheel.stat().st_size)
        cases = {}
        for key, path, want, code, status, canonical in (
            ("utf16_order_and_negative_zero", "unicode.json", expected, 0, "matched", WEIRD_CANONICAL),
            ("reordered_equivalent_json", "equivalent.json", expected, 0, "matched", WEIRD_CANONICAL),
            ("safe_numeric_boundary", "safe-number.json", control, 0, "matched", CONTROL_CANONICAL),
            ("digest_mismatch", "unicode.json", "0" * 64, 1, "digest-mismatch", WEIRD_CANONICAL),
            ("standalone_json_value", "null.json", None, 0, "canonicalized", b"null"),
        ):
            report = invoke(workspace, path, wheel, want)
            assert (report["exit"], report["status"]) == (code, status), (key, report)
            assert report["canonical_sha256"] == sha256(canonical).hexdigest()
            assert report["canonical_bytes"] == len(canonical)
            cases[key] = report
        for key, path in (
            ("duplicate_members", "duplicate.json"), ("escape_equivalent_duplicate", "escape-duplicate.json"),
            ("nonfinite", "nonfinite.json"), ("binary64_overflow", "overflow.json"),
            ("binary64_underflow", "underflow.json"), ("unsafe_integer", "unsafe-int.json"),
            ("unsafe_integral_float", "unsafe-decimal.json"), ("unpaired_surrogate", "invalid-surrogate.json"),
            ("malformed_utf8", "invalid-utf8.json"), ("nesting_limit", "too-deep.json"),
            ("byte_limit", "too-large.json"), ("outside_workspace", "../outside.json"),
            ("external_symlink", "link.json"), ("external_directory_symlink", "linked-parent/outside.json"),
            ("external_hardlink", "hardlink.json"), ("tampered_wheel", "safe-number.json"),
            ("invalid_digest", "safe-number.json"),
        ):
            digest = "not-hex" if key == "invalid_digest" else None
            report = invoke(workspace, path, wrong_wheel if key == "tampered_wheel" else wheel, digest)
            assert (report["exit"], report["status"]) == (2, "refused"), (key, report)
            assert "canonical_sha256" not in report and str(root) not in json.dumps(report)
            cases[key] = report
        assert all((workspace / name).read_bytes() == raw for name, raw in inputs.items())
    return {"status": "passed", "version": "0.1.4", "cases": cases, "inputs_unchanged": True,
            "wheel_sha256": sha256(wheel.read_bytes()).hexdigest()}


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1]).resolve()), sort_keys=True))
