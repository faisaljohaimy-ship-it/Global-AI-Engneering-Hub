"""Check local HTTP response metadata and a fixed CSS asset encoded with Brotli."""

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat


VERSION = "1.2.1"
MAX_FIXTURE = 1024
MAX_HEADER = 128
MAX_CODINGS = 8
MAX_BUDGET = 8192
CODING = re.compile(
    r"[ \t]*(?P<name>\*|[a-z][a-z0-9_.-]{0,15})"
    r"(?:[ \t]*;[ \t]*q=(?P<q>0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?))?[ \t]*",
    re.ASCII | re.IGNORECASE,
)
CSS = (
    "/* Fixed F1 synthetic CSS */\n"
    + "".join(
        f".space-{size}{{padding:{size}px;margin:{size}px;border-radius:2px;}}\n"
        for size in range(24)
    )
).encode("ascii")


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_fixture(workspace, path):
    if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
        raise ValueError("expected a relative JSON fixture under the approved workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(workspace, flags)
    try:
        for name in path.parts[:-1]:
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, file_flags, dir_fd=directory), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FIXTURE:
                raise ValueError("expected one regular single-link JSON fixture up to 1024 bytes")
            data = source.read(MAX_FIXTURE + 1)
    finally:
        os.close(directory)
    if len(data) > MAX_FIXTURE:
        raise ValueError("fixture grew beyond its byte limit")
    return json.loads(data.decode("utf-8"), object_pairs_hook=distinct_keys)


def parse_weights(header):
    parts = header.split(",")
    if len(parts) > MAX_CODINGS:
        raise ValueError("too many Accept-Encoding entries")
    weights = {}
    for part in parts:
        match = CODING.fullmatch(part)
        if match is None:
            raise ValueError("invalid bounded Accept-Encoding entry")
        name = match["name"].lower()
        if name in weights:
            raise ValueError("duplicate content coding")
        quality = match["q"]
        whole, _, fraction = (quality or "1").partition(".")
        weights[name] = int(whole) * 1000 + int(fraction.ljust(3, "0"))
    return weights


def select_encoding(header):
    if header is None:
        return "br"
    if not isinstance(header, str) or not header.isascii() or len(header) > MAX_HEADER:
        raise ValueError("expected a bounded ASCII Accept-Encoding value or null")
    if not header.strip(" \t"):
        return "identity"
    weights = parse_weights(header)
    wildcard = weights.get("*")
    br = weights.get("br", wildcard or 0)
    identity = weights.get("identity")
    if br and (identity is None or br >= identity):
        return "br"
    if identity or (identity is None and wildcard != 0):
        return "identity"
    return None


def fixture_contract(fixture):
    if not isinstance(fixture, dict) or set(fixture) != {"accept_encoding", "expected", "body_budget"}:
        raise ValueError("unexpected fixture fields")
    budget = fixture["body_budget"]
    if type(budget) is not int or not 1 <= budget <= MAX_BUDGET:
        raise ValueError("invalid response byte budget")
    expected = fixture["expected"]
    if not isinstance(expected, dict) or set(expected) != {"status", "encoding"}:
        raise ValueError("expected HTTP status and encoding")
    status, encoding = expected["status"], expected["encoding"]
    if type(status) is not int or (
        (status, encoding) not in ((200, "br"), (200, "identity"), (406, None))
    ):
        raise ValueError("unsupported expected status or encoding")
    return select_encoding(fixture["accept_encoding"]), status, encoding, budget


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def evaluate(encoding, expected_status, expected_encoding, budget):
    if version("Brotli") != VERSION:
        raise ValueError("expected the reviewed Brotli wheel version")
    import brotli

    if brotli.__version__ != VERSION:
        raise ValueError("compiled Brotli version does not match the lock")
    status = 406 if encoding is None else 200
    headers = {"vary": "Accept-Encoding"}
    if encoding == "br":
        body = brotli.compress(CSS, mode=brotli.MODE_TEXT, quality=6, lgwin=16)
        decoded = brotli.decompress(body)
        headers["content-encoding"] = "br"
    elif encoding == "identity":
        body = decoded = CSS
    else:
        body = b""
        decoded = None
    headers["content-length"] = str(len(body))
    if decoded is not None:
        headers["content-type"] = "text/css; charset=utf-8"
    if decoded is not None and decoded != CSS:
        raise ValueError("reviewed compression failed the fixed asset round trip")
    mismatches = []
    if (status, encoding) != (expected_status, expected_encoding):
        mismatches.append("response")
    if len(body) > budget:
        mismatches.append("body_budget")
    return int(bool(mismatches)), {
        "status": "contract-mismatch" if mismatches else "matched",
        "version": VERSION,
        "http_status": status,
        "encoding": encoding,
        "headers": headers,
        "encoded_bytes": len(body),
        "body_budget": budget,
        "body_sha256": digest(body),
        "source_sha256": digest(CSS),
        "decoded_sha256": digest(decoded) if decoded is not None else None,
        "mismatches": mismatches,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        contract = fixture_contract(read_fixture(args.workspace, args.fixture))
        code, result = evaluate(*contract)
    except (ImportError, OSError, RecursionError, ValueError):
        parser.exit(2, "Invalid scoped Brotli HTTP fixture or reviewed runtime unavailable.\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
