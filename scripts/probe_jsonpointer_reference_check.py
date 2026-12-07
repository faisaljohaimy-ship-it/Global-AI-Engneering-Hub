"""Replay bounded RFC 6901 references against the fixed synthetic fixture."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/jsonpointer-reference-check/check.py"
ROOT = {
    "": "empty-member", "a/b": {"~label": ["first", "second"]}, "~1": "literal-tilde-one",
    "a%20b": "literal-percent", "normal": {"01": "object-member-with-leading-zero", "-": "object-dash"},
    "rows": [{"title": "alpha"}, {"title": "beta"}], "scalar": "literal-string", "number": 1,
    "flag": True, "empty": None, "café": "composed-key", "cafe\u0301": "decomposed-key", "عنوان": "arabic-key",
}


def resolved(value):
    return {"outcome": "resolved", "value": value}


def fixture(pointer, expected):
    return json.dumps({"pointer": pointer, "expected": expected}, ensure_ascii=False).encode()


def replay(wheels, root):
    workspace = root / "reviewed"
    workspace.mkdir()
    path = workspace / "case.json"
    cases = {}

    def invoke(case, code, status, *, filename=path.name, wheelhouse=wheels):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(CHECK), "--workspace", str(workspace),
             "--wheels", str(wheelhouse), filename], capture_output=True, check=False,
            timeout=10, env={"PATH": "/usr/bin:/bin"},
        )
        report = json.loads(result.stdout)
        assert not result.stderr and (result.returncode, report["status"]) == (code, status), (case, report)
        cases[case] = {"exit": code, **report}
        return report

    def write(case, contents, code, status):
        path.write_bytes(contents)
        report = invoke(case, code, status)
        assert path.read_bytes() == contents
        return report

    unresolved = {"outcome": "unresolved"}
    invalid_pointer = {"outcome": "invalid-pointer"}
    for case, pointer, observed in (
        ("empty_pointer_selects_root", "", resolved(ROOT)),
        ("single_slash_selects_empty_key", "/", resolved("empty-member")),
        ("escaped_slash_tilde_and_array", "/a~1b/~0label/1", resolved("second")),
        ("escape_decoding_order", "/~01", resolved("literal-tilde-one")),
        ("literal_percent_is_not_decoded", "/a%20b", resolved("literal-percent")),
        ("leading_zero_object_key_valid", "/normal/01", resolved("object-member-with-leading-zero")),
        ("dash_object_key_valid", "/normal/-", resolved("object-dash")),
        ("array_zero_valid", "/rows/0/title", resolved("alpha")),
        ("array_leading_zero_unresolved", "/rows/01/title", unresolved),
        ("array_minus_one_unresolved", "/rows/-1/title", unresolved),
        ("array_dash_is_not_readable", "/rows/-", unresolved),
        ("array_out_of_range", "/rows/2/title", unresolved),
        ("scalar_cannot_be_traversed", "/scalar/0", unresolved),
        ("explicit_null_resolves", "/empty", resolved(None)),
        ("absent_member_distinct_from_null", "/missing", unresolved),
        ("bad_escape_invalid", "/a~2b", invalid_pointer),
        ("incomplete_escape_invalid", "/a~", invalid_pointer),
        ("fragment_outside_string_representation", "#/number", invalid_pointer),
        ("arabic_member_name", "/عنوان", resolved("arabic-key")),
        ("composed_key", "/café", resolved("composed-key")),
        ("decomposed_key", "/cafe\u0301", resolved("decomposed-key")),
    ):
        result = write(case, fixture(pointer, observed), 0, "matched")
        assert result == {"status": "matched", "version": "3.12", "syntax": "rfc6901-string", "result": observed}
    result = write("wrong_expected_target", fixture("/rows/1/title", resolved("alpha")), 1, "mismatch")
    assert result["result"] == resolved("beta")
    result = write("boolean_expectation_does_not_equal_integer", fixture("/number", resolved(True)), 1, "mismatch")
    assert result["result"] == resolved(1)
    result = write("expected_missing_but_null_exists", fixture("/empty", unresolved), 1, "mismatch")
    assert result["result"] == resolved(None)
    for case, raw in (
        ("supplied_document_refused", b'{"pointer":"/number","expected":{"outcome":"unresolved"},"document":{"number":0}}'),
        ("duplicate_keys_refused", b'{"pointer":"","pointer":"/x","expected":{"outcome":"unresolved"}}'),
        ("nonstandard_constant_refused", b'{"pointer":"/number","expected":{"outcome":"resolved","value":NaN}}'),
        ("pointer_too_long", fixture("/" + "ص" * 128, unresolved)),
        ("pointer_too_deep", fixture("/p" * 17, unresolved)),
        ("invalid_utf8_refused", b"\x80"),
        ("oversize_fixture_refused", b" " * 2049),
    ):
        write(case, raw, 2, "refused")
    raw = fixture("/number", resolved(1))
    path.write_bytes(raw)
    outside = root / "outside.json"
    outside.write_bytes(raw)
    (workspace / "link.json").symlink_to(outside)
    (workspace / "hardlink.json").hardlink_to(outside)
    os.mkfifo(workspace / "pipe.json")
    for label, filename in (("parent_path_refused", "../outside.json"), ("absolute_path_refused", str(outside)),
                            ("file_symlink_refused", "link.json"), ("file_hardlink_refused", "hardlink.json"),
                            ("fifo_refused", "pipe.json")):
        invoke(label, 2, "refused", filename=filename)
    assert outside.read_bytes() == raw
    altered = root / "altered"
    altered.mkdir()
    wheel = next(wheels.glob("jsonpointer-*.whl"))
    data = wheel.read_bytes()
    (altered / wheel.name).write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert invoke("same_size_tampering_refused", 2, "refused", wheelhouse=altered)["reason"] == (
        "wheel does not match its reviewed SHA-256"
    )
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    wheels = parser.parse_args().wheels.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-jsonpointer-probe-") as folder:
        result = replay(wheels, Path(folder))
    print(json.dumps({"status": "passed", "version": "3.12", "cases": result}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
