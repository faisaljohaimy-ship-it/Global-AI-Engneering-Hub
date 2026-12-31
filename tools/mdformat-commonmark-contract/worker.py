"""Format a fixture with the pinned CommonMark renderer and no extensions."""

from hashlib import sha256
from importlib.metadata import version
import json
import re
import sys


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate contract key")
        result[key] = value
    return result


def main():
    sys.path[:0] = ["/wheels/" + name for name in sys.argv[1:]]
    import mdformat

    release = version("mdformat")
    if release != "1.0.0":
        raise ValueError("Unexpected mdformat version")
    contract = json.load(sys.stdin, object_pairs_hook=unique_object)
    if not isinstance(contract, dict) or set(contract) != {"markdown", "expected_sha256"}:
        raise ValueError("Expected Markdown and its canonical hash")
    markdown, expected = contract["markdown"], contract["expected_sha256"]
    if not isinstance(markdown, str) or "\0" in markdown or len(markdown.encode("utf-8")) > 16384:
        raise ValueError("Expected up to 16 KiB of UTF-8 Markdown without NUL")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Expected a lowercase SHA-256 digest")
    options = {"wrap": "keep", "number": False}
    normalized = mdformat.text(markdown, options=options, extensions=(), codeformatters=())
    if mdformat.text(normalized, options=options, extensions=(), codeformatters=()) != normalized:
        raise ValueError("Formatting did not stabilize")
    digest = sha256(normalized.encode("utf-8")).hexdigest()
    canonical = normalized == markdown
    matched = digest == expected
    status = ("matched" if canonical else "format-drift") if matched else "mismatch"
    print(json.dumps({"status": status, "version": release, "canonical": canonical,
                      "expected_digest_matched": matched, "formatted_sha256": digest}))
    return 0 if status == "matched" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, ValueError, RecursionError) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        sys.exit(2)
