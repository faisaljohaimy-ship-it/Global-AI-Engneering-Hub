"""Replay the isolated Jinja2 AST-only synthetic fixture contract."""

import argparse
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory


ADAPTER = Path(__file__).resolve().parents[1] / "tools/jinja2-template-input-check/check.py"


def json_fixture(template, expected):
    return json.dumps({"template": template, "expected_variables": expected}, ensure_ascii=False).encode()


def probe(wheels, root):
    workspace = root / "approved"
    workspace.mkdir()
    path = workspace / "fixture.json"
    cases = {}

    def invoke(name, code, status, *, filename=path.name, wheelhouse=wheels):
        run = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(ADAPTER), "--workspace", str(workspace),
             "--runtime", str(wheelhouse), filename],
            capture_output=True, check=False, timeout=10, env={"PATH": "/usr/bin:/bin"},
        )
        report = json.loads(run.stdout)
        assert not run.stderr, (name, run.stderr)
        assert (run.returncode, report["status"]) == (code, status), (name, report)
        cases[name] = {"exit": run.returncode, **report}
        return report

    def write(name, data, code=0, status="matched"):
        path.write_bytes(data)
        report = invoke(name, code, status)
        assert path.read_bytes() == data, name
        return report

    document = json_fixture("مرحباً {{ title }}، {{ customer.name }} {{ customer[lookup] }}", ["lookup", "customer", "title"])
    report = write("interpolation_context_only", document)
    assert report["undeclared"] == ["customer", "lookup", "title"]
    assert report["missing"] == report["unexpected"] == []
    assert write("deterministic_repeat", document) == report
    string_key = json_fixture('{{ customer["العنوان"] }}', ["customer"])
    assert write("literal_string_key", string_key)["undeclared"] == ["customer"]
    assert write("literal_text_has_no_context", json_fixture("Hello {# {{ ignored }} #}", []))["undeclared"] == []
    branch = "{% if ready and priority >= limit %}{{ active }}{% elif alternate %}{{ backup }}{% else %}{{ idle }}{% endif %}"
    expected = ["active", "alternate", "backup", "idle", "limit", "priority", "ready"]
    assert write("all_if_branches_are_collected", json_fixture(branch, expected))["undeclared"] == expected
    loop = "{% for item in items %}{{ loop.index }} {{ item.title }} {{ root }}{% else %}{{ item }}{% endfor %}{{ footer }}"
    expected = ["footer", "item", "items", "root"]
    assert write("loop_scope_does_not_leak_to_else", json_fixture(loop, expected))["undeclared"] == expected
    local_only = "{% for item in items %}{% for child in item.children %}{{ loop.index }}{{ child }}{% endfor %}{% endfor %}"
    assert write("nested_loop_bindings_are_local", json_fixture(local_only, ["items"]))["undeclared"] == ["items"]
    unicode = "قائمة {% for عنصر in العناصر %}{{ عنصر.اسم }} {{ وجهة }}{% else %}{{ إخطار }}{% endfor %}"
    expected = ["إخطار", "العناصر", "وجهة"]
    assert write("arabic_identifiers", json_fixture(unicode, expected))["undeclared"] == expected
    mismatch = write("context_contract_mismatch", json_fixture("{{ present }}{{ extra }}", ["present", "required"]), 1, "mismatch")
    assert mismatch["undeclared"] == ["extra", "present"]
    assert mismatch["missing"] == ["required"] and mismatch["unexpected"] == ["extra"]
    for name, statement, node in (
        ("call_refused", "{{ greeting() }}", "Call"),
        ("filter_refused", "{{ greeting | upper }}", "Filter"),
        ("assignment_refused", "{% set local = greeting %}{{ local }}", "Assign"),
        ("macro_refused", "{% macro greeting() %}hello{% endmacro %}", "Macro"),
        ("inheritance_refused", "{% extends 'ignored-template' %}", "Extends"),
        ("loop_filter_refused", "{% for item in items if item.visible %}{{ item }}{% endfor %}", "For"),
    ):
        refused = write(name, json_fixture(statement, []), 2, "refused")
        assert refused["reason"] == f"unsupported Jinja2 syntax ({node})" and refused["line"] == 1, (name, refused)
    refused = write("float_literal_without_eval", json_fixture("{{ 1.5 }}", []), 2, "refused")
    assert refused["reason"] == "floating-point literals are outside the AST-only profile"
    neighbor = workspace / "neighbor.j2"
    marker = b"{{ local_canary_must_not_be_loaded }}"
    neighbor.write_bytes(marker)
    refused = write("include_refused_without_loader", json_fixture("{% include 'neighbor.j2' %}", []), 2, "refused")
    assert refused["reason"] == "unsupported Jinja2 syntax (Include)" and neighbor.read_bytes() == marker
    refused = write("parser_error_without_compilation", json_fixture("start\n{{ missing", []), 2, "refused")
    assert refused == {"line": 2, "reason": "invalid Jinja2 syntax", "status": "refused"}
    write("json_duplicate_key_refused", b'{"template":"a","template":"b","expected_variables":[]}', 2, "refused")
    write("expected_duplicate_refused", json_fixture("{{ name }}", ["name", "name"]), 2, "refused")
    write("expected_bad_identifier_refused", json_fixture("{{ name }}", ["a.b"]), 2, "refused")
    write("template_with_nul_refused", json_fixture("\0", []), 2, "refused")
    write("template_byte_bound", json_fixture("ص" * 2049, []), 2, "refused")
    write("fixture_byte_bound", b" " * (16 * 1024 + 1), 2, "refused")
    write("bad_utf8_refused", b"\x80", 2, "refused")
    path.write_bytes(document)
    outside = root / "outside.json"
    outside.write_bytes(document)
    (workspace / "linked.json").symlink_to(outside)
    (workspace / "hardlinked.json").hardlink_to(outside)
    os.mkfifo(workspace / "pipe.json")
    for name, filename in (
        ("outside_scope", "../outside.json"), ("symlink_refused", "linked.json"),
        ("hardlink_refused", "hardlinked.json"), ("fifo_refused", "pipe.json"),
    ):
        invoke(name, 2, "refused", filename=filename)
    assert outside.read_bytes() == document
    tampered = root / "tampered"
    tampered.mkdir()
    for wheel in wheels.glob("*.whl"):
        copyfile(wheel, tampered / wheel.name)
    broken = tampered / "jinja2-3.1.6-py3-none-any.whl"
    raw = broken.read_bytes()
    broken.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    refused = invoke("same_size_wheel_tamper", 2, "refused", wheelhouse=tampered)
    assert refused["reason"] == "wheel does not match its reviewed SHA-256"
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheelhouse", type=Path)
    wheels = parser.parse_args().wheelhouse.resolve(strict=True)
    with TemporaryDirectory(prefix="f1-jinja2-probe-") as folder:
        report = probe(wheels, Path(folder))
    print(json.dumps({"status": "passed", "version": "3.1.6", "cases": report}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
