"""Replay mixed-language bidirectional code point ordering and refusal cases."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECK = Path(__file__).resolve().parents[1] / "tools/arabic-bidi-order-contract/check.py"
MARKER = "f1-arabic-bidi-order-v1"
LOGICAL = "Report العربية 123"
VISUAL_L = "Report 123 ةيبرعلا"
VISUAL_R = "123 ةيبرعلا Report"


def fixture(text=LOGICAL, direction="L", expected=VISUAL_L):
    return {"synthetic_fixture": MARKER, "logical_text": text, "base_direction": direction,
            "expected_visual": expected}


def run_case(name, wheel, data, code, visual=None, direction=None):
    request = data if isinstance(data, bytes) else json.dumps(data).encode()
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(CHECK), "--wheel", str(wheel)],
        input=request, capture_output=True, timeout=12, check=False, env={"PATH": "/usr/bin:/bin"},
    )
    report = json.loads(result.stdout)
    assert result.returncode == code and not result.stderr, (name, result.returncode, report, result.stderr)
    assert report["status"] == ("matched", "order-mismatch", "refused")[code], (name, report)
    if visual is not None:
        assert report == {"status": report["status"], "python_bidi": "0.6.12", "algorithm": "bidi.algorithm-v5",
                          "unicode_database": "15.1.0", "base_direction": direction,
                          "visual_codepoints": [ord(char) for char in visual], "network_interfaces": ["lo"],
                          "loaded_upstream_modules": ["bidi.algorithm", "bidi.mirror"]}
    return {"case": name, "exit": code, "report": report}


def probe(wheel):
    outcomes = [
        run_case("mixed_arabic_english_ascii_numbers_ltr", wheel, fixture(), 0, VISUAL_L, "L"),
        run_case("mixed_arabic_english_ascii_numbers_rtl", wheel, fixture(direction="R", expected=VISUAL_R),
                 0, VISUAL_R, "R"),
        run_case("arabic_indic_digits_keep_order", wheel,
                 fixture("Report العربية ١٢٣", expected="Report ١٢٣ ةيبرعلا"), 0,
                 "Report ١٢٣ ةيبرعلا", "L"),
        run_case("rtl_parenthesis_mirroring", wheel, fixture("اب (12)", direction="R", expected="(12) با"),
                 0, "(12) با", "R"),
        run_case("naive_number_reversal_is_detected", wheel,
                 fixture(expected="Report 321 ةيبرعلا"), 1, VISUAL_L, "L"),
    ]
    invalid = {
        "right_to_left_override_refused": fixture("A\u202e123"),
        "right_to_left_isolate_refused": fixture("ص\u2067A"),
        "arabic_letter_mark_refused": fixture("ص\u061cA"),
        "expected_directional_control_refused": fixture(expected="A\u200fص"),
        "grapheme_join_control_refused": fixture("ص\u200dA"),
        "multiline_text_refused": fixture("Report\nالعربية 123"),
        "out_of_scope_non_arabic_unicode_refused": fixture("Report Ω العربية"),
        "base_direction_auto_refused": fixture(direction="auto"),
        "text_codepoint_bound": fixture("A" * 97),
        "duplicate_fixture_member_refused": b'{"base_direction":"L","base_direction":"R"}',
        "invalid_utf8_refused": b'\xff',
        "request_byte_bound": b' ' * 2049,
    }
    outcomes.extend(run_case(name, wheel, packet, 2) for name, packet in invalid.items())
    with TemporaryDirectory(prefix="f1-bidi-probe-") as temporary:
        altered = Path(temporary) / wheel.name
        source = wheel.read_bytes()
        altered.write_bytes(source[:-1] + bytes([source[-1] ^ 1]))
        outcomes.append(run_case("tampered_wheel_refused", altered, fixture(), 2))
        altered.unlink()
        altered.symlink_to(wheel.absolute())
        outcomes.append(run_case("symlink_wheel_refused", altered, fixture(), 2))
    return {"status": "passed", "cases": outcomes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    settings = parser.parse_args()
    print(json.dumps(probe(settings.wheel), sort_keys=True, indent=2))
