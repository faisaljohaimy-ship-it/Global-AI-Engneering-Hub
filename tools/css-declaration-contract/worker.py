"""Parse declaration tokens without rendering or resolving any CSS resources."""

import json
import re
import sys


CSS_TEXT = re.compile(r"[A-Za-z0-9 \t\n\r;:#.%!_+,\-]{1,2048}")
NAME = re.compile(r"(?:--[A-Za-z][A-Za-z0-9_-]*|[a-z][a-z0-9-]*)")
VALUE = re.compile(r"[A-Za-z0-9 #.%_+,\-]{1,128}")
VALUE_TOKEN_TYPES = {"ident", "whitespace", "hash", "number", "percentage", "dimension", "literal"}


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object member")
        result[key] = value
    return result


def validate_rows(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 24:
        raise ValueError("Expected between 1 and 24 declarations")
    for row in rows:
        if (
            not isinstance(row, dict) or set(row) != {"name", "value", "important"}
            or not isinstance(row["name"], str) or not NAME.fullmatch(row["name"])
            or not isinstance(row["value"], str) or not VALUE.fullmatch(row["value"])
            or not row["value"].strip() or type(row["important"]) is not bool
        ):
            raise ValueError("Invalid bounded declaration entry")


def run():
    sys.path[:0] = [f"/wheels/{name}" for name in sys.argv[1:]]
    import tinycss2

    data = json.load(sys.stdin.buffer, object_pairs_hook=unique_pairs)
    if not isinstance(data, dict) or set(data) != {"css", "expected"}:
        raise ValueError("Expected a CSS declaration contract")
    css, expected = data["css"], data["expected"]
    if not isinstance(css, str) or not CSS_TEXT.fullmatch(css):
        raise ValueError("Expected a short literal CSS declaration list")
    validate_rows(expected)
    rows = []
    for node in tinycss2.parse_blocks_contents(css, skip_whitespace=True):
        if node.type != "declaration" or any(token.type not in VALUE_TOKEN_TYPES for token in node.value):
            raise ValueError("Expected valid literal declarations")
        rows.append({
            "name": node.name if node.name.startswith("--") else node.lower_name,
            "value": tinycss2.serialize(node.value).strip(),
            "important": node.important,
        })
    validate_rows(rows)
    matches = rows == expected
    return (0 if matches else 1), {
        "status": "matched" if matches else "declaration-mismatch",
        "version": tinycss2.__version__,
        "declarations": rows,
    }


if __name__ == "__main__":
    try:
        code, report = run()
    except (ValueError, RecursionError) as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(code)
