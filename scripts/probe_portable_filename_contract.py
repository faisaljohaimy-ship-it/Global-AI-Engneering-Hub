"""Replay synthetic cross-platform filename and collision cases."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools/portable-filename-contract/check.py"
PYTHON = "/usr/bin/python3.13"


def contract(names, accepted, unique=True):
    return {"names": names, "expected_valid": accepted, "expected_unique": unique}


def probe(wheel):
    cases = {}

    def call(name, document, expected_exit, expected_valid=None, unique=None, artifact=wheel):
        data = document if isinstance(document, bytes) else json.dumps(document).encode()
        result = subprocess.run(
            [PYTHON, "-I", "-B", str(CHECKER), "--wheel", str(artifact)],
            input=data, capture_output=True, timeout=12, check=False,
        )
        report = json.loads(result.stdout)
        assert result.returncode == expected_exit, (name, result.returncode, report)
        status = {0: "matched", 1: "name-policy-mismatch", 2: "refused"}[expected_exit]
        assert report["status"] == status
        if expected_valid is not None:
            assert report["per_name_valid"] == expected_valid and report["unique_under_nfc_casefold"] == unique
            assert report["version"] == "3.3.1"
        cases[name] = {"exit": expected_exit, **report}

    call("portable_utf8_names", contract(["Résumé.pdf", "تصميم.md", "notes.txt"], [True] * 3),
         0, [True] * 3, True)
    call("reserved_or_path_names", contract(["NUL.md", "com1.txt", "folder/a", "folder\\a", "doc.", "two?"],
                                             [False] * 6), 0, [False] * 6, True)
    call("nfc_collision", contract(["e\u0301.png", "é.png"], [True, True], False), 0, [True, True], False)
    call("casefold_collision", contract(["Evidence.JSON", "evidence.json"], [True, True], False),
         0, [True, True], False)
    call("invalid_names_do_not_count_as_collisions", contract(["NUL", "nul"], [False, False]),
         0, [False, False], True)
    call("configured_byte_bound", contract(["A" * 120, "A" * 121], [True, False]),
         0, [True, False], True)
    call("dot_segments_are_not_artifact_names", contract([".", "..", ".profile"], [False, False, True]),
         0, [False, False, True], True)
    call("windows_device_aliases", contract(["COM1 .txt", "con .txt", "NUL .txt", "CONIN$.txt", "CONOUT$.txt"],
                                             [False] * 5), 0, [False] * 5, True)
    call("wrong_validity_expectation", contract(["evidence."], [True]), 1, [False], True)
    call("missed_portability_collision", contract(["evidence.json", "EVIDENCE.JSON"], [True, True]),
         1, [True, True], False)
    for name, document in (
        ("caller_platform_refused", {**contract(["evidence"], [True]), "platform": "linux"}),
        ("too_many_names", contract(["A"] * 25, [True] * 25)),
        ("non_boolean_expectation", contract(["A"], [1])),
        ("missing_name_mapping", contract(["A"], [])),
        ("unpaired_surrogate", contract(["\ud800"], [True])),
        ("malformed_json", b'{"names":'),
        ("duplicate_keys", b'{"names":["A"],"names":["A"],"expected_valid":[true],"expected_unique":true}'),
        ("oversized_stdin", b" " * 8193),
    ):
        call(name, document, 2)
    with TemporaryDirectory(prefix="f1-portable-names-probe-") as private:
        staged = Path(private) / wheel.name
        sample = contract(["evidence"], [True])
        staged.write_bytes(wheel.read_bytes() + b"modified")
        call("tampered_wheel", sample, 2, artifact=staged)
        staged.unlink()
        staged.symlink_to(wheel)
        call("linked_wheel", sample, 2, artifact=staged)
    return {"status": "passed", "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    print(json.dumps(probe(parser.parse_args().wheel.resolve(strict=True)), indent=2))
