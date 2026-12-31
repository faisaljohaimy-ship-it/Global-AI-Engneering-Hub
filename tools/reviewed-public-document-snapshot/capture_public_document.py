"""Capture one pre-reviewed public Markdown document and verify it offline.

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


HOST = "raw.githubusercontent.com"
PURPOSE = "published-engineering-documentation"
MAX_DOCUMENT = 128 * 1024
MAX_ALLOWLIST = 32 * 1024
MAX_ARCHIVE = 8 * MAX_DOCUMENT
SAFE_ID = re.compile(r"[a-z0-9][a-z0-9.-]{0,79}")
OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
REVISION = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"[a-f0-9]{64}")
LICENSE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+-]{0,63}")
SOURCE_FIELDS = {
    "id", "publisher", "repository", "revision", "tag", "document_path",
    "license", "license_path", "purpose", "sha256",
}


class IntakeError(ValueError):
    pass


def exact_match(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def safe_path(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 400
        and all(exact_match(COMPONENT, part) for part in value.split("/"))
    )


def unique_object(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise IntakeError("duplicate-json-key")
        row[key] = value
    return row


def load_json_file(path, limit):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise IntakeError("regular-json-file-required")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise IntakeError("json-file-too-large")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)
    except IntakeError:
        raise
    except (ValueError, RecursionError):
        raise IntakeError("invalid-json-file") from None


def validate_source(row):
    if not isinstance(row, dict) or row.keys() != SOURCE_FIELDS:
        raise IntakeError("invalid-source-fields")
    repository = row["repository"].split("/") if isinstance(row["repository"], str) else []
    publisher = row["publisher"]
    if (
        not exact_match(SAFE_ID, row["id"])
        or len(repository) != 2
        or not exact_match(OWNER, repository[0])
        or not exact_match(COMPONENT, repository[1])
        or not isinstance(publisher, str)
        or not 1 <= len(publisher.strip()) <= 120
        or len(publisher) > 120
        or not publisher.isprintable()
        or not exact_match(REVISION, row["revision"])
        or not exact_match(COMPONENT, row["tag"])
        or not safe_path(row["document_path"])
        or not row["document_path"].endswith(".md")
        or not exact_match(LICENSE, row["license"])
        or not safe_path(row["license_path"])
        or not exact_match(DIGEST, row["sha256"])
        or row["purpose"] != PURPOSE
    ):
        raise IntakeError("invalid-reviewed-source")
    return row


def select_source(allowlist, identifier):
    table = load_json_file(allowlist, MAX_ALLOWLIST)
    if (
        not isinstance(table, dict)
        or table.keys() != {"schema_version", "sources"}
        or type(table["schema_version"]) is not int
        or table["schema_version"] != 1
        or not isinstance(table["sources"], list)
        or not 1 <= len(table["sources"]) <= 40
    ):
        raise IntakeError("invalid-allowlist")
    sources = {}
    for source in table["sources"]:
        row = validate_source(source)
        if row["id"] in sources:
            raise IntakeError("duplicate-source-id")
        sources[row["id"]] = row
    if identifier not in sources:
        raise IntakeError("source-not-allowlisted")
    return sources[identifier]


def target_path(source, field):
    return f"/{source['repository']}/{source['revision']}/{source[field]}"


def fetch(source):
    # This transport has no redirect, proxy, cookie or credential handling.
    connection = http.client.HTTPSConnection(HOST, port=443, timeout=8)
    try:
        connection.request(
            "GET", target_path(source, "document_path"),
            headers={"Accept": "text/plain, text/markdown", "Accept-Encoding": "identity",
                     "User-Agent": "F1-reviewed-document-snapshot/1.0"},
        )
        with connection.getresponse() as response:
            if response.status != 200:
                raise IntakeError("redirect-refused" if 300 <= response.status < 400 else "public-read-failed")
            if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() not in {
                "text/plain", "text/markdown",
            }:
                raise IntakeError("unexpected-content-type")
            if response.getheader("Content-Encoding", "identity").strip().lower() != "identity":
                raise IntakeError("encoded-response-refused")
            body = response.read(MAX_DOCUMENT + 1)
    finally:
        connection.close()
    return body


def receipt(source, body):
    if not 1 <= len(body) <= MAX_DOCUMENT:
        raise IntakeError("document-size-outside-limit")
    digest = sha256(body).hexdigest()
    if digest != source["sha256"]:
        raise IntakeError("publisher-document-digest-mismatch")
    try:
        document = body.decode("utf-8")
    except UnicodeDecodeError:
        raise IntakeError("document-is-not-utf8") from None
    if "\x00" in document:
        raise IntakeError("binary-document-refused")
    metadata = {
        "id": source["id"],
        "publisher": source["publisher"],
        "purpose": source["purpose"],
        "tag": source["tag"],
        "revision": source["revision"],
        "source_url": f"https://{HOST}{target_path(source, 'document_path')}",
        "license": source["license"],
        "license_url": f"https://{HOST}{target_path(source, 'license_path')}",
        "sha256": digest,
        "bytes": len(body),
    }
    return {"schema_version": 1, "receipt": metadata, "document_utf8": document}


def capture(source, path):
    if path.exists() or path.is_symlink():
        raise IntakeError("archive-already-exists")
    archive = receipt(source, fetch(source))
    # A complete private file appears atomically, and an existing destination is preserved.
    with tempfile.NamedTemporaryFile(dir=path.parent) as staged:
        staged.write((json.dumps(archive, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        staged.flush()
        os.link(staged.name, path)
    return archive["receipt"]


def verify(source, path):
    archive = load_json_file(path, MAX_ARCHIVE)
    if (
        not isinstance(archive, dict)
        or not isinstance(archive.get("document_utf8"), str)
        or type(archive.get("schema_version")) is not int
        or not isinstance(archive.get("receipt"), dict)
        or type(archive["receipt"].get("bytes")) is not int
    ):
        raise IntakeError("archive-receipt-mismatch")
    if archive != receipt(source, archive["document_utf8"].encode("utf-8")):
        raise IntakeError("archive-receipt-mismatch")
    return archive["receipt"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "verify"))
    parser.add_argument("--allowlist", required=True, type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--archive", required=True, type=Path)
    args = parser.parse_args()
    try:
        source = select_source(args.allowlist, args.source)
        if args.action == "capture":
            metadata = capture(source, args.archive)
        else:
            metadata = verify(source, args.archive)
    except IntakeError as error:
        print(json.dumps({"status": "failed", "reason": str(error)}), file=sys.stderr)
        return 1
    except (OSError, http.client.HTTPException, UnicodeError):
        print(json.dumps({"status": "failed", "reason": "archive-or-transport-unavailable"}), file=sys.stderr)
        return 1
    print(json.dumps({"status": "passed", "action": args.action, **metadata}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
