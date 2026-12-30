"""Check a synthetic tenant-role decision table with a fixed Casbin model."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat


VERSION = "1.43.0"
MAX_BYTES = 16 * 1024
SLUG = re.compile(r"[a-z][a-z0-9_-]{0,31}")
MODEL = """
[request_definition]
r = sub, dom, obj, act
[policy_definition]
p = role, dom, obj, act, eft
[role_definition]
g = _, _, _
[policy_effect]
e = some(where (p.eft == allow)) && !some(where (p.eft == deny))
[matchers]
m = g(r.sub, p.role, r.dom) && r.dom == p.dom && r.obj == p.obj && r.act == p.act
"""


def reject_duplicate(keys):
    result = {}
    for name, value in keys:
        if name in result:
            raise ValueError("duplicate decision-table JSON key")
        result[name] = value
    return result


def read_table(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace):
        raise ValueError("decision table is outside the authorized workspace")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or source.suffix != ".json":
            raise ValueError("expected a regular JSON decision table up to 16 KiB")
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("decision table grew beyond 16 KiB")
    table = json.loads(data.decode("utf-8"), object_pairs_hook=reject_duplicate)
    if not isinstance(table, dict) or set(table) != {"memberships", "rules", "checks"}:
        raise ValueError("expected a membership, rule and check table")
    contracts = {
        "memberships": (("subject", "role", "tenant"), None, 64),
        "rules": (("role", "tenant", "resource", "action"), "effect", 64),
        "checks": (("subject", "tenant", "resource", "action"), "expected", 32),
    }
    for section, (fields, attribute, limit) in contracts.items():
        rows = table[section]
        if not isinstance(rows, list) or not 1 <= len(rows) <= limit:
            raise ValueError(f"expected 1 to {limit} {section} rows")
        required = set(fields) | ({attribute} if attribute else set())
        for row in rows:
            if not isinstance(row, dict) or set(row) != required:
                raise ValueError(f"invalid keys in {section} row")
            if any(not isinstance(row[name], str) or not SLUG.fullmatch(row[name]) for name in fields):
                raise ValueError(f"expected restricted names in {section} row")
            if attribute == "expected" and type(row[attribute]) is not bool:
                raise ValueError("expected decisions must be Boolean")
            if attribute == "effect" and row[attribute] not in ("allow", "deny"):
                raise ValueError("rule effect must be allow or deny")
    return table


def evaluate(table):
    if version("casbin") != VERSION or version("simpleeval") != "1.0.8":
        raise ValueError("expected the reviewed PyCasbin runtime")
    import casbin

    model = casbin.Model()
    model.load_model_from_text(MODEL)
    check = casbin.Enforcer(model)
    # Casbin role links are reflexive. Distinct namespaces keep principal names from acting as memberships.
    for row in table["memberships"]:
        principal = f"principal:{row['subject']}"
        role = f"role:{row['role']}"
        if not check.add_grouping_policy(principal, role, row["tenant"]):
            raise ValueError("duplicate membership")
    for row in table["rules"]:
        role = f"role:{row['role']}"
        if not check.add_policy(role, row["tenant"], row["resource"], row["action"], row["effect"]):
            raise ValueError("duplicate decision rule")

    results = []
    for position, row in enumerate(table["checks"], start=1):
        principal = f"principal:{row['subject']}"
        decision = check.enforce(principal, row["tenant"], row["resource"], row["action"])
        results.append({"case": position, "expected": row["expected"], "allowed": decision})
    return int(any(row["allowed"] != row["expected"] for row in results)), {"version": VERSION, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("table", type=Path)
    args = parser.parse_args()
    try:
        code, result = evaluate(read_table(args.workspace, args.table))
    except (ImportError, OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
