"""Extract extended grapheme cluster endpoints from bounded UTF-8 input."""

from hashlib import sha256
import json
from pathlib import Path
import sys


VERSION = "2026.12.2"
NATIVE_SHA256 = "013edac2f742870e614141d1b6a0356cdd21cb6e32e02713ded1ef5f16575e9c"
MAX_POINTS = 1024


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate grapheme contract member")
        result[key] = value
    return result


def run():
    sys.path.insert(0, "/verified")
    import regex
    from regex import _regex

    if regex.__version__ != VERSION or sha256(Path(_regex.__file__).read_bytes()).hexdigest() != NATIVE_SHA256:
        raise ValueError("Native regex binding does not match")
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"), object_pairs_hook=unique_pairs)
    if not isinstance(request, dict) or set(request) != {"text", "expected_boundaries"}:
        raise ValueError("Expected only text and expected boundaries")
    source, expected = request["text"], request["expected_boundaries"]
    if not isinstance(source, str) or len(source) > MAX_POINTS or "\x00" in source:
        raise ValueError("Expected short Unicode text without nulls")
    source.encode("utf-8")
    if (
        not isinstance(expected, list) or len(expected) > MAX_POINTS
        or any(type(offset) is not int or not 1 <= offset <= len(source) for offset in expected)
        or expected != sorted(set(expected))
        or (expected[-1] if expected else 0) != len(source)
    ):
        raise ValueError("Expected strictly increasing endpoints ending at text length")
    observed = [match.end() for match in regex.finditer(r"\X", source, flags=regex.VERSION1, timeout=0.25)]
    matched = observed == expected
    return (0 if matched else 1), {
        "status": "matched" if matched else "boundary-mismatch",
        "version": VERSION, "cluster_count": len(observed), "boundary_codepoints": observed,
    }


if __name__ == "__main__":
    try:
        code, report = run()
    except (ValueError, RecursionError, TimeoutError) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report))
    raise SystemExit(code)
