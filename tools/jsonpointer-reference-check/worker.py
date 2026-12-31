"""Resolve RFC 6901 string pointers against a fixed synthetic JSON document."""

import json
import socket
import sys


VERSION = "3.12"
DOCUMENT = {
    "": "empty-member",
    "a/b": {"~label": ["first", "second"]},
    "~1": "literal-tilde-one",
    "a%20b": "literal-percent",
    "normal": {"01": "object-member-with-leading-zero", "-": "object-dash"},
    "rows": [{"title": "alpha"}, {"title": "beta"}],
    "scalar": "literal-string",
    "number": 1,
    "flag": True,
    "empty": None,
    "café": "composed-key",
    "cafe\u0301": "decomposed-key",
    "عنوان": "arabic-key",
}


def distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate fixture key")
    return result


def reject_constant(_value):
    raise ValueError("expected standard JSON values")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def read_request():
    data = json.loads(sys.stdin.buffer.read(2049).decode("utf-8"), object_pairs_hook=distinct_keys,
                      parse_constant=reject_constant)
    if not isinstance(data, dict) or set(data) != {"pointer", "expected"}:
        raise ValueError("fixture requires a pointer and expected result")
    pointer, expected = data["pointer"], data["expected"]
    if not isinstance(pointer, str) or len(pointer.encode("utf-8")) > 256 or pointer.count("/") > 16:
        raise ValueError("pointer exceeds the reviewed bounds")
    if not isinstance(expected, dict) or "outcome" not in expected:
        raise ValueError("expected result must declare its outcome")
    if expected["outcome"] == "resolved" and set(expected) == {"outcome", "value"}:
        return pointer, canonical(expected)
    if expected["outcome"] in ("unresolved", "invalid-pointer") and set(expected) == {"outcome"}:
        return pointer, canonical(expected)
    raise ValueError("expected result has an unsupported shape")


def observe(jsonpointer, pointer):
    try:
        reference = jsonpointer.JsonPointer(pointer)
    except jsonpointer.JsonPointerException:
        return {"outcome": "invalid-pointer"}
    try:
        value = reference.resolve(DOCUMENT)
    except jsonpointer.JsonPointerException:
        return {"outcome": "unresolved"}
    # The library exposes JSON Patch's array-append marker. A read-only
    # JSON Pointer cannot resolve that nonexistent array member.
    if isinstance(value, jsonpointer.EndOfList):
        return {"outcome": "unresolved"}
    return {"outcome": "resolved", "value": value}


def main():
    try:
        pointer, expected = read_request()
    except (ValueError, RecursionError):
        return 2, {"status": "refused", "reason": "invalid bounded JSON Pointer fixture"}
    sys.path.insert(0, sys.argv[1])
    import jsonpointer

    if jsonpointer.__version__ != VERSION or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("unexpected pinned package or isolated network namespace")
    jsonpointer.VERBOSE_EXCEPTIONS = False
    original = canonical(DOCUMENT)
    result = observe(jsonpointer, pointer)
    if canonical(DOCUMENT) != original:
        raise RuntimeError("the read-only resolver changed the synthetic document")
    matched = canonical(result) == expected
    return int(not matched), {
        "status": "matched" if matched else "mismatch", "version": VERSION,
        "syntax": "rfc6901-string", "result": result,
    }


if __name__ == "__main__":
    code, report = main()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    raise SystemExit(code)
