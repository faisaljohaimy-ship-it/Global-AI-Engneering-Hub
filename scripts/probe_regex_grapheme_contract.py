"""Replay synthetic Unicode grapheme boundary contracts."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKER = Path(__file__).resolve().parents[1] / "tools" / "regex-grapheme-contract" / "check.py"


def probe(wheel):
    outcomes = {}

    def check(name, data, expected_code, artifact=wheel, observed=None):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=True).encode("utf-8")
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(CHECKER), "--wheel", str(artifact)],
            input=raw, capture_output=True, timeout=12, check=False,
        )
        report = json.loads(result.stdout)
        assert result.returncode == expected_code, (name, result.returncode, report)
        assert report["status"] == {0: "matched", 1: "boundary-mismatch", 2: "refused"}[expected_code]
        if observed is not None:
            assert report["boundary_codepoints"] == observed
            assert report["cluster_count"] == len(observed)
        outcomes[name] = {"exit": result.returncode, **report}

    good = (
        ("combining_latin", "e\u0301x", [2, 3]),
        ("arabic_diacritics", "ع\u064eل\u064eم", [2, 4, 5]),
        ("emoji_zwj", "👩\u200d💻A", [3, 4]),
        ("regional_indicators", "🇸🇦🇬🇧🇯", [2, 4, 5]),
        ("crlf", "A\r\nB", [1, 3, 4]),
        ("empty", "", []),
        ("leading_combining_mark", "\u0301X", [1, 2]),
    )
    for name, value, boundaries in good:
        check(name, {"text": value, "expected_boundaries": boundaries}, 0, observed=boundaries)
    check("naive_code_point_split", {"text": "e\u0301x", "expected_boundaries": [1, 2, 3]}, 1, observed=[2, 3])
    check("incorrect_emoji_split", {"text": "👩\u200d💻", "expected_boundaries": [1, 2, 3]}, 1, observed=[3])
    for name, request in (
        ("pattern_override_refused", {"text": "A", "expected_boundaries": [1], "pattern": "."}),
        ("descending_offsets", {"text": "AB", "expected_boundaries": [2, 1]}),
        ("duplicate_offsets", {"text": "AB", "expected_boundaries": [1, 1, 2]}),
        ("boolean_offset", {"text": "A", "expected_boundaries": [True]}),
        ("missing_endpoint", {"text": "ABC", "expected_boundaries": [1, 2]}),
        ("null_character", {"text": "\x00", "expected_boundaries": [1]}),
        ("unpaired_surrogate", {"text": "\ud800", "expected_boundaries": [1]}),
        ("text_limit", {"text": "A" * 1025, "expected_boundaries": [1025]}),
        ("duplicate_fields", b'{"text":"A","text":"B","expected_boundaries":[1]}'),
        ("byte_limit", b" " * 16385),
    ):
        check(name, request, 2)
    with TemporaryDirectory(prefix="f1-grapheme-fixture-") as private:
        altered = Path(private) / wheel.name
        altered.write_bytes(wheel.read_bytes() + b"modified")
        check("tampered_wheel", {"text": "A", "expected_boundaries": [1]}, 2, artifact=altered)
        altered.unlink()
        altered.symlink_to(wheel)
        check("symlink_wheel", {"text": "A", "expected_boundaries": [1]}, 2, artifact=altered)
    return {"status": "passed", "cases": outcomes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    print(json.dumps(probe(parser.parse_args().wheel.resolve(strict=True)), indent=2))
