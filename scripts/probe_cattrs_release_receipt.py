"""Record source-bound cattrs acceptance on synthetic inputs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]
TOOL = "tools/cattrs-release-receipt"
INPUTS = (
    "catalog/registry.json", "governance/policies/skill-fabric.json",
    "engineering_os/__init__.py", "engineering_os/contracts.py", "engineering_os/governor.py",
    "scripts/probe_cattrs_release_receipt.py", "scripts/security_scan.py", "swarm/phase3/cage.py",
    "skills/cattrs-release-receipt-review/SKILL.md",
    *(f"{TOOL}/{name}" for name in ("README.md", "check.py", "requirements.lock", "worker.py")),
)


def source_hashes():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in INPUTS}


def assert_cases(wheelhouse):
    first = {"name": "build", "status": "passed", "attempts": "2"}
    second = {"name": "rollback", "status": "pending", "attempts": 0}
    positive = {"version": "119", "sha": "1" * 40, "checks": [first, second]}
    variants = {
        "nested-extra-field": dict(first, unexpected="synthetic"),
        "boolean-rejected-as-integer": dict(first, attempts=True),
        "fraction-rejected-as-integer": dict(first, attempts=1.8),
        "missing-nested-field": {"name": "build", "status": "passed"},
        "invalid-status": dict(first, status="approved"),
    }
    cases = [
        ("integer-string-conversion", json.dumps(positive), 0),
        *((name, json.dumps(dict(positive, checks=[check])), 1) for name, check in variants.items()),
        ("duplicate-check-names", json.dumps(dict(positive, checks=[first, first])), 1),
        ("duplicate-json-fields", json.dumps(positive)[:-1] + ',"version":120}', 1),
    ]
    normalized = dict(positive, version=119, checks=[dict(first, attempts=2), second])
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
    command = [sys.executable, "-B", str(ROOT / TOOL / "check.py")]
    receipts = []
    with TemporaryDirectory(prefix="f1-cattrs-probe-") as path:
        fixture = Path(path) / "receipt.json"
        for name, text, expected in cases:
            data = text.encode()
            fixture.write_bytes(data)
            start = time.perf_counter()
            run = subprocess.run([*command, "--input", str(fixture), "--wheels", str(wheelhouse)],
                                 cwd=ROOT, capture_output=True, check=False, timeout=12)
            verdict = json.loads(run.stdout)
            if (run.returncode != expected or run.stderr or fixture.read_bytes() != data
                    or verdict["input_sha256"] != sha256(data).hexdigest()
                    or verdict["isolation"] != {"filesystem": True, "network": True}):
                raise RuntimeError(f"Unexpected execution boundary or result in {name}")
            if expected == 0 and (
                    verdict["normalized_sha256"] != sha256(canonical).hexdigest()
                    or (verdict["checks"], verdict["passes"]) != (2, 1)):
                raise RuntimeError("Normalization disagrees with the fixed receipt")
            receipts.append({"case": name, "exit": run.returncode, "result": verdict,
                             "elapsed_ms": round((time.perf_counter() - start) * 1000, 2)})
        refused = subprocess.run([*command, "--input", str(fixture), "--wheels", str(Path(path) / "unavailable")],
                                 cwd=ROOT, capture_output=True, check=False, timeout=12)
        if refused.returncode != 2 or json.loads(refused.stdout) != {"status": "refused"}:
            raise RuntimeError("Missing reviewed artifacts must be refused")
        receipts.append({"case": "missing-wheels", "exit": 2, "result": {"status": "refused"}})
    return receipts


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--wheels", type=Path, required=True)
    args = parser.parse_args()
    before = source_hashes()
    receipts = assert_cases(args.wheels.resolve())
    if source_hashes() != before:
        raise RuntimeError("Candidate files changed while testing")
    report = {"status": "passed", "scope": "local synthetic receipt", "source_sha256": before,
              "cases": receipts, "native_host_activation_verified": False}
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
