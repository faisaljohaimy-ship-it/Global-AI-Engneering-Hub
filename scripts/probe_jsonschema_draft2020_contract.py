"""Run the local jsonschema contract acceptance cases without network."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


WORKER = Path(__file__).resolve().parents[1] / "tools/jsonschema-draft2020-contract/check.py"
ENVELOPE = "f1-jsonschema-draft2020-v1"
LOCAL = {"asset": {"id": "item-001"}, "mode": "local"}
REVIEWED = {**LOCAL, "mode": "reviewed", "reference": "ticket-001", "evidence": "ref-001"}
WHEEL = "jsonschema-4.26.0-py3-none-any.whl"


def document(instance, expected_valid):
    return {"synthetic_fixture": ENVELOPE, "instance": instance, "expected_valid": expected_valid}


def execute(wheels, workspace, filename):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(WORKER), "--wheels", str(wheels),
         "--workspace", str(workspace), "--contract", filename],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    return result.returncode, json.loads(result.stdout)


def case(name, wheels, workspace, filename, wanted_code, wanted_report):
    code, report = execute(wheels, workspace, filename)
    if code != wanted_code or any(report.get(key) != value for key, value in wanted_report.items()):
        raise RuntimeError(f"Unexpected acceptance result: {name} [{code}] {report}")
    return {"case": name, "exit": code, "report": report}


def file_case(name, wheels, workspace, value, wanted_code, wanted_report):
    filename = name + ".json"
    content = value if isinstance(value, bytes) else json.dumps(value).encode()
    (workspace / filename).write_bytes(content)
    return case(name, wheels, workspace, filename, wanted_code, wanted_report)


def semantic_case(name, wheels, workspace, instance, expected, actual, keywords):
    return file_case(name, wheels, workspace, document(instance, expected), int(expected != actual), {
        "status": "matched" if expected == actual else "mismatch",
        "draft": "2020-12",
        "jsonschema": "4.26.0",
        "valid": actual,
        "keywords": keywords,
        "external_registry_refused": True,
        "network_interfaces": ["lo"],
    })


def semantic_cases(wheels, workspace):
    invalid_asset = {**LOCAL, "asset": {"id": "invalid"}}
    missing_evidence = {key: value for key, value in REVIEWED.items() if key != "evidence"}
    cases = (
        ("local-ref-accepted", LOCAL, True, True, []),
        ("reviewed-evidence-accepted", REVIEWED, True, True, []),
        ("local-ref-pattern-rejected", invalid_asset, False, False, ["pattern"]),
        ("dependent-evidence-required", missing_evidence, False, False, ["dependentRequired"]),
        ("conditional-evidence-unevaluated", {**LOCAL, "evidence": "ref-001"}, False, False,
         ["unevaluatedProperties"]),
        ("unevaluated-extra-property", {**REVIEWED, "extra": "synthetic"}, False, False,
         ["unevaluatedProperties"]),
        ("asset-id-trailing-lf-rejected", {**LOCAL, "asset": {"id": "item-001\n"}},
         False, False, ["maxLength"]),
        ("reference-trailing-lf-rejected", {**REVIEWED, "reference": "ticket-001\n"},
         False, False, ["maxLength"]),
        ("evidence-trailing-lf-rejected", {**REVIEWED, "evidence": "ref-001\n"},
         False, False, ["maxLength", "unevaluatedProperties"]),
        ("expected-validity-mismatch", invalid_asset, True, False, ["pattern"]),
    )
    return [semantic_case(name, wheels, workspace, instance, expected, actual, keywords)
            for name, instance, expected, actual, keywords in cases]


def refusal_cases(wheels, workspace):
    common = {"status": "refused"}
    wrong_schema = {**document(LOCAL, True), "schema": {"$ref": "https://example.invalid/arbitrary"}}
    repeated = b'{"synthetic_fixture":"f1-jsonschema-draft2020-v1","expected_valid":true,' \
               b'"expected_valid":false,"instance":{}}'
    invalid = (
        ("caller-schema-forbidden", wrong_schema),
        ("duplicate-fixture-key", repeated),
        ("fixture-marker-required", {"instance": LOCAL, "expected_valid": True}),
        ("malformed-json-rejected", b'{"synthetic_fixture":'),
        ("oversized-fixture-rejected", b" " * 8193),
    )
    results = [file_case(name, wheels, workspace, value, 2, common) for name, value in invalid]
    good = workspace / "reviewed-evidence-accepted.json"
    outside = workspace.parent / "outside.json"
    outside.write_bytes(good.read_bytes())
    (workspace / "external-link.json").symlink_to(outside)
    (workspace / "unapproved-directory").symlink_to(workspace.parent, target_is_directory=True)
    (workspace / "hardlinked.json").hardlink_to(outside)
    linked_root = workspace.parent / "linked-root"
    linked_root.symlink_to(workspace, target_is_directory=True)
    results.extend([
        case("outside-root-denied", wheels, workspace, "../outside.json", 2, common),
        case("symlink-denied", wheels, workspace, "external-link.json", 2, common),
        case("hardlink-denied", wheels, workspace, "hardlinked.json", 2, common),
        case("intermediate-symlink-denied", wheels, workspace, "unapproved-directory/outside.json", 2, common),
        case("root-symlink-denied", wheels, linked_root, good.name, 2, common),
    ])
    bad_wheels = workspace.parent / "wrong-wheels"
    bad_wheels.mkdir()
    shutil.copyfile(wheels / WHEEL, bad_wheels / WHEEL)
    with (bad_wheels / WHEEL).open("ab") as handle:
        handle.write(b"not the reviewed artifact")
    results.append(case("wheel-digest-mismatch-refused", bad_wheels, workspace, good.name, 2, {
        **common, "reason": f"Unreviewed wheel bytes for {WHEEL}",
    }))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="f1-jsonschema-probe-") as temporary:
        workspace = Path(temporary) / "fixtures"
        workspace.mkdir()
        results = semantic_cases(args.wheels, workspace) + refusal_cases(args.wheels, workspace)
    print(json.dumps({"status": "passed", "cases": results}, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
