"""Classify candidate names while retaining index-only verdicts."""

from importlib.metadata import version
import json
import ntpath
from pathlib import Path
import sys
import unicodedata


def without_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate name contract member")
        result[key] = value
    return result


def run():
    sys.path.insert(0, str(Path.cwd() / sys.argv[1]))
    from pathvalidate import is_valid_filename

    request = json.loads(Path("request.json").read_text(encoding="utf-8"), object_pairs_hook=without_duplicate_keys)
    if not isinstance(request, dict) or set(request) != {"names", "expected_valid", "expected_unique"}:
        raise ValueError("Expected names with validity and uniqueness expectations")
    names, expected, unique = request["names"], request["expected_valid"], request["expected_unique"]
    if not isinstance(names, list) or not 1 <= len(names) <= 24:
        raise ValueError("Expected 1 to 24 candidate names")
    if any(not isinstance(name, str) or len(name.encode("utf-8")) > 240 for name in names):
        raise ValueError("Expected UTF-8 names within the input bound")
    if not isinstance(expected, list) or len(expected) != len(names) or any(type(item) is not bool for item in expected):
        raise ValueError("Expected one validity Boolean per candidate name")
    if type(unique) is not bool:
        raise ValueError("Expected a uniqueness Boolean")
    valid = [
        name not in (".", "..")
        and not ntpath.isreserved(name)
        and is_valid_filename(name, platform="universal", max_len=120, fs_encoding="utf-8", check_reserved=True)
        for name in names
    ]
    normalized = [unicodedata.normalize("NFC", name).casefold() for name, accepted in zip(names, valid) if accepted]
    observed_unique = len(normalized) == len(set(normalized))
    matches = valid == expected and observed_unique == unique
    return (0 if matches else 1), {
        "status": "matched" if matches else "name-policy-mismatch", "version": version("pathvalidate"),
        "per_name_valid": valid, "unique_under_nfc_casefold": observed_unique,
    }


if __name__ == "__main__":
    try:
        code, output = run()
    except (ValueError, RecursionError) as error:
        code, output = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(output))
    raise SystemExit(code)
