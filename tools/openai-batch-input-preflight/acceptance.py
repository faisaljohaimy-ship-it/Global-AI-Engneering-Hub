"""Exercise the envelope-only Batch preflight with synthetic JSONL fixtures."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


MARKER = "SYNTHETIC_BODY_MUST_NOT_BE_ECHOED"


def request(custom_id, endpoint="/v1/responses", model="fixture-model"):
    return {"custom_id": custom_id, "method": "POST", "url": endpoint,
            "body": {"model": model, "input": MARKER}}


def fixtures(root):
    cases = [
        ("valid.jsonl", [request("synthetic-1"), request("synthetic-2")], 0, None, None),
        ("duplicate.jsonl", [request("synthetic-1"), request("synthetic-1")], 1, "duplicate-custom-id", 2),
        ("wrong-endpoint.jsonl", [request("synthetic-1"), request("synthetic-2", "/v1/embeddings")], 1, "endpoint-mismatch", 2),
        ("wrong-method.jsonl", [dict(request("synthetic-1"), method="GET")], 1, "expected-post", 1),
        ("mixed-models.jsonl", [request("synthetic-1"), request("synthetic-2", model="other-fixture")], 1, "mixed-models", 2),
        ("malformed.jsonl", [request("synthetic-1"), "malformed JSON fixture"], 1, "invalid-jsonl-row", 2),
        ("shape.jsonl", [dict(request("synthetic-1"), body=[])], 1, "expected-body-object", 1),
    ]
    for name, rows, *_ in cases:
        (root / name).write_text("".join((json.dumps(row) if isinstance(row, dict) else row) + "\n" for row in rows),
                                 encoding="utf-8")
    return cases


def hashes(root):
    return {source.name: hashlib.sha256(source.read_bytes()).hexdigest() for source in root.glob("*.jsonl")}


def main():
    validator = Path(__file__).with_name("validate_batch_input.py").resolve()
    with TemporaryDirectory(prefix="f1-batch-input-") as directory:
        root = Path(directory)
        cases = fixtures(root)
        original = hashes(root)
        run_info = {}
        for name, _, code, reason, line in cases:
            observed = subprocess.run([
                sys.executable, "-B", str(validator), "--synthetic", "--endpoint", "/v1/responses", "--", name,
            ], cwd=root, text=True, capture_output=True, timeout=8)
            result = json.loads(observed.stdout)
            if observed.returncode != code or result.get("reason") != reason or result.get("line") != line:
                raise AssertionError(f"{name}: unexpected status or row")
            if observed.stderr or any(v in observed.stdout for v in (MARKER, "synthetic-1", "fixture-model")):
                raise AssertionError(f"{name}: unexpected data in diagnostics")
            if code == 0 and result.get("rows") != 2:
                raise AssertionError("valid fixture row count was not reported")
            run_info[name] = {"exit": code, **result}
        denied = subprocess.run([sys.executable, "-B", str(validator), "--endpoint", "/v1/responses",
                                 "--", "valid.jsonl"], cwd=root, text=True, capture_output=True, timeout=8)
        if denied.returncode != 1 or json.loads(denied.stdout).get("reason") != "synthetic-input-confirmation-required":
            raise AssertionError("synthetic confirmation gate did not reject")
        if hashes(root) != original:
            raise AssertionError("input changed")
        os.mkfifo(root / "pipe.jsonl", 0o600)
        pipe = subprocess.run([sys.executable, "-B", str(validator), "--synthetic", "--endpoint",
                               "/v1/responses", "--", "pipe.jsonl"], cwd=root, text=True,
                              capture_output=True, timeout=8)
        if pipe.returncode != 1 or json.loads(pipe.stdout).get("reason") != "regular-file-required":
            raise AssertionError("nonregular input was not rejected")
        run_info["without-synthetic-confirmation"] = {"exit": denied.returncode, **json.loads(denied.stdout)}
        run_info["pipe.jsonl"] = {"exit": pipe.returncode, **json.loads(pipe.stdout)}
        print(json.dumps({"status": "passed", "checks": run_info, "inputs_unchanged": True, "data_echo": False,
                          "validator_sha256": hashlib.sha256(validator.read_bytes()).hexdigest()},
                         indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
