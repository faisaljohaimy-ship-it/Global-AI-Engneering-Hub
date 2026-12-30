"""Replay the strict read-only NDJSON export fixture contract."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/jsonlines-ndjson-framing/check.py"
FIRST = b'{"id":1,"label":"only-in-the-fixture"}\n'
SECOND = b'{"id":2,"extra":{"set":true}}\n'
RECORDS = FIRST + SECOND


def verify(wheels):
    results = {}
    with TemporaryDirectory(prefix="f1-jsonlines-probe-") as folder:
        root = Path(folder)
        project = root / "workspace"
        project.mkdir()
        selected = project / "export.ndjson"

        def call(label, count, filename=selected.name, local_wheels=wheels):
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(CHECK), "--workspace", str(project),
                 "--fixture", filename, "--wheels", str(local_wheels), "--expected-rows", str(count)],
                capture_output=True, check=False, timeout=12, env={"PATH": "/usr/bin:/bin"},
            )
            assert b"only-in-the-fixture" not in result.stdout and b"only-in-the-fixture" not in result.stderr
            results[label] = {"exit": result.returncode, "report": json.loads(result.stdout)}

        accepted = {
            "unicode_line_and_paragraph_inside_object": FIRST + '{"ar":"أول\u2028ثان\u2029ثالث"}\n'.encode(),
            "crlf_terminators": RECORDS.replace(b"\n", b"\r\n"),
            "lf_terminators": RECORDS,
        }
        for label, data in accepted.items():
            selected.write_bytes(data)
            call(label, 2)
            assert selected.read_bytes() == data
        for label, data in {"too_few_rows": FIRST, "too_many_rows": RECORDS + b'{}\n'}.items():
            selected.write_bytes(data)
            call(label, 2)
        invalid = {
            "terminal_newline_missing": (RECORDS[:-1], 2, "missing-terminal-lf"),
            "empty_file": (b"", 1, "missing-terminal-lf"),
            "malformed_second_row": (FIRST + b'{"id":\n', 2, "invalid-object-row"),
            "arrays_are_not_object_rows": (FIRST + b'[1,2]\n', 2, "invalid-object-row"),
            "invalid_utf8": (FIRST + b'{"bytes":"\xff"}\n', 2, "invalid-object-row"),
            "nested_duplicate_keys": (FIRST + b'{"sample":{"x":1,"x":2}}\n', 2, "invalid-object-row"),
            "nonstandard_number": (FIRST + b'{"number":NaN}\n', 2, "invalid-object-row"),
            "blank_second_row": (FIRST + b' \t\r\n', 2, "blank-row"),
            "utf8_bom_midstream": (FIRST + b'\xef\xbb\xbf' + SECOND, 2, "invalid-row-framing"),
            "json_text_sequence_marker": (FIRST + b'\x1e' + SECOND, 2, "invalid-row-framing"),
            "carriage_return_within_record": (FIRST + b'{"id":\r2}\n', 2, "invalid-row-framing"),
            "row_byte_limit": (b'{"str":"' + b'a' * 2048 + b'"}\n', 1, "row-bound-exceeded"),
            "physical_row_count_limit": (b'{}\n' * 101, 101, "row-bound-exceeded"),
        }
        for label, (data, _, _) in invalid.items():
            selected.write_bytes(data)
            call(label, 2)
        selected.write_bytes(RECORDS)
        call("expected_count_out_of_bounds", 0)
        outside = root / "outside.ndjson"
        outside.write_bytes(RECORDS)
        call("outside_workspace", 2, "../outside.ndjson")
        (project / "link.ndjson").symlink_to(outside)
        call("symbolic_link_refused", 2, "link.ndjson")
        (project / "hardlink.ndjson").hardlink_to(outside)
        call("hard_link_refused", 2, "hardlink.ndjson")
        os.mkfifo(project / "pipe.ndjson")
        call("fifo_refused", 2, "pipe.ndjson")
        selected.write_bytes(b"x" * (64 * 1024 + 1))
        call("total_byte_limit", 2)
        selected.write_bytes(RECORDS)
        altered = root / "altered"
        altered.mkdir()
        for wheel in wheels.glob("*.whl"):
            data = wheel.read_bytes()
            if wheel.name.startswith("jsonlines"):
                data = data[:-1] + bytes([data[-1] ^ 1])
            (altered / wheel.name).write_bytes(data)
        call("same_size_wheel_tampering_refused", 2, local_wheels=altered)

    common = {"expected_rows": 2, "network_interfaces": ["lo"], "version": "4.0.0"}
    for label in accepted:
        assert results[label] == {"exit": 0, "report": {**common, "status": "matched", "observed_rows": 2}}, results[label]
    for label, actual in {"too_few_rows": 1, "too_many_rows": 3}.items():
        assert results[label] == {"exit": 1, "report": {
            **common, "status": "row-count-mismatch", "observed_rows": actual,
        }}, results[label]
    for label, (_, line, reason) in invalid.items():
        assert results[label] == {"exit": 1, "report": {
            **common, "status": "invalid-ndjson", "line": line, "reason": reason,
        }}, (label, results[label])
    for label in ("expected_count_out_of_bounds", "outside_workspace", "symbolic_link_refused",
                  "hard_link_refused", "fifo_refused", "total_byte_limit", "same_size_wheel_tampering_refused"):
        assert results[label]["exit"] == 2 and results[label]["report"]["status"] == "refused", (label, results[label])
        # Temporary paths in OS error text do not belong in replay evidence.
        results[label]["report"] = {"status": "refused"}
    return {"status": "passed", "version": "4.0.0", "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    print(json.dumps(verify(parser.parse_args().wheels.resolve(strict=True)), indent=2, sort_keys=True))
