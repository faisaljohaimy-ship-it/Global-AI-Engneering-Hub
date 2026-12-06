"""Execute the reviewed pure Python Unicode BiDi V5 submodule only."""

import json
import socket
import sys
from types import ModuleType
import unicodedata


PUBLISHER_VERSION = "0.6.12"
UNICODE_DATABASE_VERSION = "15.1.0"
MARKER = "f1-arabic-bidi-order-v1"
ASCII_PUNCTUATION = " ,.'-:;()/"


def unique_members(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate BiDi contract member")
    return result


def supported_character(char):
    if char.isascii():
        return char.isalnum() or char in ASCII_PUNCTUATION
    # Limit the Unicode profile to Arabic letters and Arabic-Indic digits.
    return ("\u0600" <= char <= "\u06ff" and unicodedata.category(char) in ("Lo", "Nd"))


def fixture_from(data):
    fixture = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members)
    if (not isinstance(fixture, dict)
            or set(fixture) != {"synthetic_fixture", "logical_text", "base_direction", "expected_visual"}
            or fixture["synthetic_fixture"] != MARKER or fixture["base_direction"] not in ("L", "R")):
        raise ValueError("Expected the approved single-line BiDi fixture")
    for value in (fixture["logical_text"], fixture["expected_visual"]):
        if (not isinstance(value, str) or not 1 <= len(value) <= 96 or not value.strip()
                or not all(supported_character(char) for char in value)):
            raise ValueError("Expected bounded Arabic and ASCII text without formatting controls")
    return fixture


def layout(fixture):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Expected a freshly isolated network namespace")
    if unicodedata.unidata_version != UNICODE_DATABASE_VERSION:
        raise RuntimeError("Expected the reviewed Python Unicode database")
    # The upstream package initializer always imports the Rust wrapper. Load just
    # the two verified source modules through an empty in-process package path.
    package = ModuleType("bidi")
    package.__path__ = ["/verified/bidi"]
    sys.modules["bidi"] = package
    from bidi.algorithm import get_display

    visual = get_display(fixture["logical_text"], base_dir=fixture["base_direction"])
    modules = sorted(name for name in sys.modules if name.startswith("bidi."))
    if modules != ["bidi.algorithm", "bidi.mirror"]:
        raise RuntimeError("Unexpected Python BiDi module loaded")
    passed = visual == fixture["expected_visual"]
    return (0 if passed else 1), {
        "status": "matched" if passed else "order-mismatch", "python_bidi": PUBLISHER_VERSION,
        "algorithm": "bidi.algorithm-v5", "unicode_database": UNICODE_DATABASE_VERSION,
        "base_direction": fixture["base_direction"], "visual_codepoints": [ord(char) for char in visual],
        "network_interfaces": ["lo"], "loaded_upstream_modules": modules,
    }


def main():
    try:
        fixture = fixture_from(sys.stdin.buffer.read(2049))
    except (ValueError, RecursionError):
        code, report = 2, {"status": "refused", "reason": "Invalid or out-of-scope synthetic BiDi fixture"}
    else:
        code, report = layout(fixture)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
