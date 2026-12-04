"""Validate an explicitly synthetic subset of OpenAI Batch JSONL envelopes offline."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import sys


ENDPOINTS = ("/v1/responses", "/v1/chat/completions", "/v1/embeddings")
FIELDS = {"custom_id", "method", "url", "body"}
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 1000


class BatchInputError(ValueError):
    def __init__(self, reason: str, line: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.line = line


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("duplicate JSON field")
        document[key] = value
    return document


def reject_constant(_value: str) -> None:
    raise ValueError("non-finite JSON number")


def read_synthetic(path: Path) -> bytes:
    root = Path.cwd().resolve()
    requested = path if path.is_absolute() else root / path
    if requested.suffix != ".jsonl" or ".." in requested.parts or not requested.is_relative_to(root):
        raise BatchInputError("select-local-jsonl")
    candidate = root
    for piece in requested.relative_to(root).parts:
        candidate = candidate / piece
        if candidate.is_symlink():
            raise BatchInputError("symlink-outside-preflight")
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(candidate, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise BatchInputError("regular-file-required")
            content = stream.read(MAX_BYTES + 1)
    except OSError:
        raise BatchInputError("unreadable-input") from None
    if len(content) > MAX_BYTES:
        raise BatchInputError("local-size-limit")
    return content


def decode_line(raw: bytes, line: int) -> dict:
    try:
        row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise BatchInputError("invalid-jsonl-row", line) from None
    if not isinstance(row, dict) or row.keys() != FIELDS:
        raise BatchInputError("invalid-envelope-fields", line)
    return row


def validate_batch(path: Path, endpoint: str) -> int:
    if endpoint not in ENDPOINTS:
        raise BatchInputError("endpoint-outside-preflight")
    content = read_synthetic(path)
    if not content:
        raise BatchInputError("empty-batch")
    rows = content.split(b"\n", MAX_ROWS + 1)
    if not rows[-1]:
        rows.pop()
    if len(rows) > MAX_ROWS:
        raise BatchInputError("local-row-limit")
    seen_ids: set[str] = set()
    model = None
    for line, raw in enumerate(rows, 1):
        row = decode_line(raw, line)
        custom_id = row["custom_id"]
        if not isinstance(custom_id, str) or not custom_id.strip():
            raise BatchInputError("invalid-custom-id", line)
        if custom_id in seen_ids:
            raise BatchInputError("duplicate-custom-id", line)
        seen_ids.add(custom_id)
        if row["method"] != "POST":
            raise BatchInputError("expected-post", line)
        if row["url"] != endpoint:
            raise BatchInputError("endpoint-mismatch", line)
        body = row["body"]
        if not isinstance(body, dict):
            raise BatchInputError("expected-body-object", line)
        row_model = body.get("model")
        if not isinstance(row_model, str) or not row_model.strip():
            raise BatchInputError("expected-model-string", line)
        if model is None:
            model = row_model
        elif model != row_model:
            raise BatchInputError("mixed-models", line)
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true", help="confirm this authorized input contains only synthetic data")
    parser.add_argument("--endpoint", choices=ENDPOINTS, required=True)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        if not args.synthetic:
            raise BatchInputError("synthetic-input-confirmation-required")
        rows = validate_batch(args.input, args.endpoint)
    except BatchInputError as error:
        print(json.dumps({"status": "failed", "reason": error.reason, "line": error.line}))
        return 1
    print(json.dumps({"status": "passed", "rows": rows, "scope": "local-envelope"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
