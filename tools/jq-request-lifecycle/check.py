"""Check request lifecycle sequences in one bounded JSON Lines event file."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import subprocess


VERSION = "1.8.2"
BINARY_SHA256 = "b1c22172dd303f3be49e935aa56aa48a8b7a46e0bc838b4997d3bb451495870f"
MAX_BYTES = 256 * 1024
MAX_EVENTS = 1000
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
FILTER = """
group_by(.request_id)
| map(sort_by(.line) | map(.event) | . == ["started", "finished"]) as $checks
| {requests: ($checks | length), invalid_sequences: ($checks | map(select(. == false)) | length)}
"""


def unique_mapping(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate JSON object key")
    return mapping


def events(source):
    with source.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("event file exceeds 256 KiB")
    lines = raw.decode("utf-8").splitlines()
    if not 1 <= len(lines) <= MAX_EVENTS:
        raise ValueError("provide between 1 and 1000 JSON Lines events")
    selected = []
    for index, line in enumerate(lines, 1):
        try:
            row = json.loads(line, object_pairs_hook=unique_mapping)
        except (ValueError, RecursionError):
            raise ValueError(f"line {index} must be valid JSON without duplicate object keys") from None
        request = row.get("request_id") if isinstance(row, dict) else None
        event = row.get("event") if isinstance(row, dict) else None
        if not isinstance(request, str) or not REQUEST_ID.fullmatch(request) or event not in ("started", "finished"):
            raise ValueError(f"line {index} must contain a simple request_id and a started or finished event")
        selected.append({"request_id": request, "event": event, "line": index})
    return selected


def review(binary, workspace, entry):
    with binary.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("jq executable does not match the reviewed Linux x86_64 build")
    if entry.is_absolute():
        raise ValueError("entry must be relative to the authorized workspace")
    source = (workspace / entry).resolve(strict=True)
    if not source.is_relative_to(workspace) or not source.is_file() or source.suffix not in {".jsonl", ".ndjson"}:
        raise ValueError("entry must be JSON Lines inside the authorized workspace")
    selected = events(source)
    command = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", str(binary), "/tool/jq",
        "/tool/jq", "--compact-output", FILTER,
    ]
    result = subprocess.run(command, cwd="/", input=json.dumps(selected), capture_output=True,
                            text=True, timeout=10, check=False)
    if result.returncode:
        raise ValueError(f"the isolated jq assertion failed (exit {result.returncode})")
    return {"events": len(selected), **json.loads(result.stdout)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = review(args.binary.resolve(strict=True), args.workspace.resolve(strict=True), args.entry)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "unavailable", "reason": str(error)}))
        return 2
    passed = result["invalid_sequences"] == 0
    print(json.dumps({"status": "passed" if passed else "sequence-findings", "version": VERSION, **result}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
