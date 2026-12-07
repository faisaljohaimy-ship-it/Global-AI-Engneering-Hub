"""Normalize an approved synthetic URI without fetching it."""

from importlib.metadata import version
import json
import re
import socket
import sys


HOSTS = {"fixture.example", "fixture.invalid"}
SCHEMES = {"http", "https"}
VERSION = "2.0.0"


def unique_keys(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("Duplicate synthetic fixture member")
        document[key] = value
    return document


def fixture_from(data):
    document = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
    if (not isinstance(document, dict)
            or set(document) != {"synthetic_fixture", "uri", "expected_normalized"}
            or document["synthetic_fixture"] != "f1-rfc3986-uri-v1"):
        raise ValueError("Expected a marked synthetic URI fixture")
    return document


def synthetic_reference(value, parser, validator):
    if (not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,240}", value)
            or re.search(r"%(?![A-Fa-f0-9]{2})", value)):
        raise ValueError("Expected a bounded printable ASCII URI with valid percent escapes")
    reference = parser(value)
    if (not reference.scheme or reference.scheme.lower() not in SCHEMES
            or not reference.host or reference.host.lower() not in HOSTS
            or not reference.authority or reference.authority.lower() != reference.host.lower()):
        raise ValueError("Expected an absolute HTTP(S) URI on a fixed synthetic host without port or user info")
    validator.validate(reference)
    if reference.unsplit() != value:
        raise ValueError("URI parser would repair characters outside the accepted syntax")
    return reference


def result_from(document):
    if sorted(name for _, name in socket.if_nameindex()) != ["lo"]:
        raise RuntimeError("Offline network namespace unavailable")
    sys.path.insert(0, sys.argv[1])
    from rfc3986 import exceptions, uri_reference, validators

    if version("rfc3986") != VERSION:
        raise RuntimeError("Unexpected RFC3986 package version")

    checker = (validators.Validator().require_presence_of("scheme", "host")
               .check_validity_of("scheme", "host", "path", "query", "fragment"))
    try:
        reference = synthetic_reference(document["uri"], uri_reference, checker)
        synthetic_reference(document["expected_normalized"], uri_reference, checker)
    except exceptions.RFC3986Exception as error:
        raise ValueError("Invalid RFC3986 URI components") from error

    normalized = reference.normalize().unsplit()
    matched = normalized == document["expected_normalized"]
    return (0 if matched else 1), {
        "status": "matched" if matched else "normalization-mismatch",
        "normalized": normalized,
        "rfc3986": VERSION,
        "network_interfaces": ["lo"],
    }


def main():
    try:
        code, result = result_from(fixture_from(sys.stdin.buffer.read(2049)))
    except (ValueError, RecursionError):
        code, result = 2, {"status": "refused", "reason": "Invalid or out-of-scope synthetic URI fixture"}
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
