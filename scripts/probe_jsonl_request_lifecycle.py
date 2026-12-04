"""Verify jq catches missing, reversed, and duplicate request lifecycle events."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(binary, tool, workspace, pairs, code, expected):
    source = workspace / "requests.ndjson"
    source.write_text("".join(json.dumps({"request_id": key, "event": event}) + "\n" for key, event in pairs),
                      encoding="utf-8")
    before = source.read_bytes()
    run = subprocess.run([sys.executable, "-B", str(tool), "--binary", str(binary),
                          "--workspace", str(workspace), "--entry", source.name],
                         capture_output=True, text=True, timeout=15, check=False)
    result = json.loads(run.stdout)
    if run.returncode != code or (result.get("requests"), result.get("invalid_sequences")) != expected:
        raise RuntimeError(f"unexpected case: {run.stdout} {run.stderr}")
    if source.read_bytes() != before:
        raise RuntimeError("lifecycle review changed the input")
    return {"exit": run.returncode, **result}


def probe(binary, tool):
    with tempfile.TemporaryDirectory(prefix="f1-jsonl-lifecycle-") as folder:
        workspace = Path(folder)
        good = [("a", "started"), ("b", "started"), ("b", "finished"), ("a", "finished")]
        bad = [
            ("a", "started"),
            ("b", "finished"), ("b", "started"),
            ("c", "started"), ("c", "finished"), ("c", "finished"),
        ]
        cases = {
            "interleaved-valid": verify(binary, tool, workspace, good, 0, (2, 0)),
            "three-lifecycle-findings": verify(binary, tool, workspace, bad, 1, (3, 3)),
        }
        source = workspace / "duplicate.ndjson"
        content = (
            '{"request_id": "hidden", "request_id": "a", "event": "started"}\n'
            '{"request_id": "a", "event": "finished"}\n'
        )
        source.write_text(content, encoding="utf-8")
        run = subprocess.run([sys.executable, "-B", str(tool), "--binary", str(binary),
                              "--workspace", str(workspace), "--entry", source.name],
                             capture_output=True, text=True, timeout=15, check=False)
        result = json.loads(run.stdout)
        if run.returncode != 2 or "duplicate object keys" not in result.get("reason", ""):
            raise RuntimeError(f"duplicate request ID field was not rejected: {run.stdout} {run.stderr}")
        if source.read_text(encoding="utf-8") != content:
            raise RuntimeError("lifecycle review changed the input")
        cases["duplicate-object-keys"] = {"exit": run.returncode, **result}
    return {"status": "passed", "cases": cases, "files_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--tool", type=Path, default=Path(__file__).parent.parent / "tools/jq-request-lifecycle/check.py")
    args = parser.parse_args()
    print(json.dumps(probe(args.binary.resolve(strict=True), args.tool.resolve(strict=True)), indent=2))


if __name__ == "__main__":
    main()
