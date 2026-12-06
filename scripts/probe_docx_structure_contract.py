"""Replay the generated DOCX structure contract on private synthetic JSON fixtures."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parent.parent / "tools" / "docx-structure-contract" / "check.py"
REVIEWED_VERSION = "1.2.0"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def binary(paragraphs, header, expected_levels, expected_header):
    value = {"paragraphs": [{"text": text, "level": level} for level, text in paragraphs],
             "header": header, "expected": {"heading_levels": expected_levels, "primary_header": expected_header}}
    return json.dumps(value, ensure_ascii=False).encode()


def checked_run(wheelhouse, workspace, name, exit_code, expected):
    result = subprocess.run([sys.executable, "-I", "-B", str(CHECKER), "--wheelhouse", str(wheelhouse),
                             "--workspace", str(workspace), "--fixture", name],
                            capture_output=True, check=False, timeout=15)
    if result.returncode != exit_code or result.stderr:
        raise AssertionError((name, result.returncode, result.stdout, result.stderr))
    value = json.loads(result.stdout)
    if any(value.get(key) != match for key, match in expected.items()):
        raise AssertionError((name, value, expected))
    return {"exit": exit_code, "report": value, "stdout_sha256": hashlib.sha256(result.stdout).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    args = parser.parse_args()
    reviewed_wheels = args.wheelhouse.resolve(strict=True)
    good_paragraphs = [(1, "Release design"), (0, "Heading2 is plain body text"), (2, "التحقق"), (3, "Details")]
    actual = {"heading_levels": [1, 2, 3], "primary_header": True}
    cases = {}
    with TemporaryDirectory() as directory:
        temporary = Path(directory)
        workspace = temporary / "fixture"
        workspace.mkdir()
        available = {
            "heading-contract.json": binary(good_paragraphs, "F1 > Text", [1, 2, 3], True),
            "plain-document.json": binary([(0, "Heading1"), (0, "Heading2")], None, [], False),
            "heading-order.json": binary(good_paragraphs, "F1 > Text", [1, 3, 2], True),
            "header-mismatch.json": binary(good_paragraphs, "F1 > Text", [1, 2, 3], False),
            "strict-text.json": binary([(0, '<w:headerReference xmlns:w="http://example.org/"/>')], None, [], False),
        }
        rejected = {
            "invalid-level.json": binary([(4, "Invented level")], None, [], False),
            "bool-level.json": binary([(True, "Not a level")], None, [], False),
            "overlong.json": binary([(0, "x" * 121)], None, [], False),
            "out-of-scope-count.json": binary([(0, "Paragraph")] * 11, None, [], False),
            "control-character.json": binary([(0, "hello\nworld")], None, [], False),
            "xml-archive.json": b'{"paragraphs":[],"header":null,"expected":{},"docx":"public.docx"}',
            "duplicate.json": b'{"paragraphs":[{"level":0,"text":"Value"}],"header":null,"header":null,"expected":{}}',
            "oversized.json": b" " * 8193,
            "artifact.docx": b"PK\x03\x04",
            "non-utf8.json": b"\xff",
        }
        for name, payload in (available | rejected).items():
            (workspace / name).write_bytes(payload)
        outside = temporary / "outside.json"
        outside.write_bytes(available["heading-contract.json"])
        (workspace / "symlink.json").symlink_to(outside)
        (workspace / "hardlink.json").hardlink_to(outside)
        os.mkfifo(workspace / "fifo.json")
        before = {name: digest(workspace / name) for name in (available | rejected)}
        base = {"version": REVIEWED_VERSION, "status": "matched"}
        cases["heading_style_and_internal_header"] = checked_run(reviewed_wheels, workspace, "heading-contract.json", 0,
                                                                  {**base, "actual": actual})
        cases["no_false_body_heading"] = checked_run(reviewed_wheels, workspace, "plain-document.json", 0,
                                                      {**base, "actual": {"heading_levels": [], "primary_header": False}})
        cases["literal_markup_is_text"] = checked_run(reviewed_wheels, workspace, "strict-text.json", 0,
                                                       {**base, "actual": {"heading_levels": [], "primary_header": False}})
        cases["controlled_wrong_heading_order"] = checked_run(reviewed_wheels, workspace, "heading-order.json", 1,
                                                               {**base,"status":"structure-mismatch", "actual":actual})
        cases["controlled_wrong_header_expectation"] = checked_run(reviewed_wheels, workspace, "header-mismatch.json", 1,
                                                                     {**base,"status":"structure-mismatch", "actual":actual})
        for name in (*rejected, "../outside.json", "symlink.json", "hardlink.json", "fifo.json"):
            cases[name] = checked_run(reviewed_wheels, workspace, name, 2, {"status": "refused"})
        wheel_names = ("python_docx-1.2.0-py3-none-any.whl",
                       "lxml-6.2.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
                       "typing_extensions-4.16.0-py3-none-any.whl")
        changed = temporary / "changed-wheels"
        changed.mkdir()
        for name in wheel_names:
            shutil.copyfile(reviewed_wheels / name, changed / name)
        with (changed / wheel_names[-1]).open("r+b") as target:
            target.write(b"\xca")
        cases["modified_dependency_wheel"] = checked_run(changed, workspace, "heading-contract.json", 2,
                                                          {"status":"refused", "reason":"wheel digest does not match the reviewed package set"})
        repeat = checked_run(reviewed_wheels, workspace, "heading-contract.json", 0, {**base,"actual":actual})
        if repeat != cases["heading_style_and_internal_header"] or before != {name:digest(workspace / name) for name in before}:
            raise AssertionError("fixture inputs or repeated result changed")
    print(json.dumps({"version": REVIEWED_VERSION, "status": "passed", "cases": cases,
                      "wheel_sha256": {name:digest(reviewed_wheels / name) for name in wheel_names},
                      "inputs_unchanged": True, "repeatable": True},sort_keys=True))


if __name__ == "__main__":
    main()
