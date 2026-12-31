"""Test a synthetic role/action decision table with a fixed reviewed OPA policy."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile


BINARY_SHA256 = "5a3fe2aee94c370a5cdf59acca2101e2a48ae17d2cf911d45f0af6cdd3fe4e6a"
BINARY_BYTES = 64_806_307
MAX_BYTES = 64 * 1024
NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")


def bounded_file(path, limit):
    file = os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        file.close()
        raise ValueError("Expected a bounded regular input file.")
    return file


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON key in decision table.")
        result[key] = value
    return result


def is_name(value):
    return isinstance(value, str) and NAME.fullmatch(value) is not None


def validated_table(path):
    with bounded_file(path, MAX_BYTES) as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Decision table exceeded 64 KiB.")
    table = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(table, dict) or set(table) != {"allowed_roles", "cases"}:
        raise ValueError("Expected allowed_roles and cases in the decision table.")
    roles_by_action, cases = table["allowed_roles"], table["cases"]
    if not isinstance(roles_by_action, dict) or not 1 <= len(roles_by_action) <= 128:
        raise ValueError("Expected 1 to 128 action entries.")
    for action, roles in roles_by_action.items():
        if not is_name(action) or not isinstance(roles, list) or len(roles) > 128 or not all(map(is_name, roles)):
            raise ValueError("Expected a slug and a list of role slugs for each action.")
        if len(set(roles)) != len(roles):
            raise ValueError("Duplicate roles in an action.")
    if not isinstance(cases, list) or not 2 <= len(cases) <= 128:
        raise ValueError("Expected 2 to 128 decision cases.")
    labels, combinations, outcomes = set(), set(), set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"label", "role", "action", "allow"}:
            raise ValueError("Each case requires label, role, action, and allow.")
        if not all(is_name(case[key]) for key in ("label", "role", "action")) or type(case["allow"]) is not bool:
            raise ValueError("Expected case slugs and a Boolean decision.")
        combination = (case["role"], case["action"])
        if case["label"] in labels or combination in combinations:
            raise ValueError("Duplicate case label or role/action combination.")
        labels.add(case["label"])
        combinations.add(combination)
        outcomes.add(case["allow"])
    if outcomes != {True, False}:
        raise ValueError("Provide explicit expected allow and deny decisions.")
    return table, labels


def check(opa, table, labels):
    source = Path(__file__).resolve().parent
    with bounded_file(opa, BINARY_BYTES) as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("The OPA executable does not match the reviewed asset.")
    with tempfile.TemporaryDirectory(prefix="f1-opa-") as folder:
        directory = Path(folder)
        for name in ("policy.rego", "policy_test.rego"):
            shutil.copyfile(source / name, directory / name)
        (directory / "cases.json").write_text(json.dumps({"f1_fixture": table}), encoding="utf-8")
        result = subprocess.run(
            [str(opa), "test", "--fail-on-empty", "--format=json", "policy.rego", "policy_test.rego", "cases.json"],
            cwd=directory, env={"HOME": folder, "LANG": "C.UTF-8"}, check=False, capture_output=True, text=True, timeout=20,
        )
    if result.returncode not in (0, 2):
        raise ValueError("OPA could not execute the reviewed decision tests.")
    report = json.loads(result.stdout)
    if not isinstance(report, list) or len(report) != 1 or report[0].get("name") != "test_expected_decision":
        raise ValueError("OPA did not return the expected test report.")
    decisions = report[0].get("sub_results", {})
    if set(decisions) != labels or any(details.get("error") or details.get("skip") for details in decisions.values()):
        raise ValueError("OPA did not evaluate every requested decision case.")
    failed = sorted(label for label, details in decisions.items() if details.get("fail"))
    if bool(failed) != (result.returncode == 2):
        raise ValueError("The OPA status disagrees with its decision results.")
    return {"version": "1.23.0", "evaluated": len(decisions), "failed": failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opa", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("decision_table", type=Path)
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        path = workspace / args.decision_table
        if path.suffix != ".json" or not path.parent.resolve(strict=True).is_relative_to(workspace):
            parser.error("The .json fixture must be within the approved workspace.")
        table, labels = validated_table(path)
        result = check(args.opa.absolute(), table, labels)
    except (OSError, RecursionError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
