"""Search the existing capability catalogue with optional, source-bound local observations."""

import hashlib
import json
import os
import pathlib
import platform
import subprocess

from sdk.engineering_sdk import git, read_audit_file

from . import control, skill_fabric


CATALOG = "catalog/registry.json"
POLICY = "governance/policies/skill-fabric.json"
ACTIVATION = "activation/tools.json"
OWNERSHIP = "governance/policies/component-ownership.json"
QUALIFICATION_PRIORITY = {
    "grafana/k6": (1, "Load thresholds complement browser checks", "local executable", "positive and negative thresholds"),
    "dequelabs/axe-core": (2, "Accessibility rules complement Playwright", "local script in pinned Chromium", "RTL before and after"),
    "open-telemetry/opentelemetry-collector": (3, "OTLP traces complement application logs", "local receiver only", "two trace outcomes"),
}
TEST_STATUSES = {"passed", "failed", "blocked", "not-verified"}
PROOF_SOURCE_KEYS = {"sources", "tracked_sources"}
CATEGORY_PRIORITY = {category: rank for rank, category in enumerate(
    ("quality", "engineering", "infrastructure", "enterprise", "ai", "cinema"), start=4,
)}
PROBE_SOURCES = {
    "grafana/k6": "scripts/probe_f1_candidates.py",
    "open-telemetry/opentelemetry-collector": "scripts/probe_f1_candidates.py",
    "dequelabs/axe-core": "scripts/probe_f1_accessibility.cjs",
    "microsoft/playwright": "scripts/probe_f1_accessibility.cjs",
    "microsoft/playwright-mcp": "scripts/probe_f1_browser_mcp.py",
    "ChromeDevTools/chrome-devtools-mcp": "scripts/probe_f1_browser_mcp.py",
}
INTAKE_SOURCES = {
    "skill:postgres-index-review": ("scripts/probe_postgres_index_review.cjs",
                                    "skills/postgres-index-review/references/query-missing-indexes.md",
                                    "skills/postgres-index-review/LICENSE"),
    "skill:skill-intake-validation": ("tools/openai-skill-validator/check.py",
                                      "tools/openai-skill-validator/quick_validate.py"),
    "openai/codex-skill-validator": ("tools/openai-skill-validator/check.py",
                                    "tools/openai-skill-validator/quick_validate.py",
                                    "tools/openai-skill-validator/NOTICE", "tools/openai-skill-validator/LICENSE"),
}


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def environment_identity():
    identity = os.environ.get("CODEX_ENVIRONMENT_ID") or platform.node()
    return hashlib.sha256(identity.encode()).hexdigest()


def by_id(rows, key="id"):
    indexed = {}
    seen = set()
    for row in rows:
        name = row[key]
        if not isinstance(name, str) or not name or name.casefold() in seen:
            raise ValueError(f"invalid or duplicate capability identifier: {name!r}")
        indexed[name] = row
        seen.add(name.casefold())
    return indexed


def sources():
    catalog = by_id(control.read(control.ROOT / CATALOG))
    policy, _ = skill_fabric.load()
    skills = by_id(policy["skills"])
    activation = by_id(control.read(control.ROOT / ACTIVATION)["tools"])
    views = by_id(control.capabilities())
    expected = set(catalog) | {f"skill:{name}" for name in skills}
    if set(views) != expected or not activation.keys() <= catalog.keys():
        raise ValueError("catalogue, skill policy and capability view disagree")
    if any(row.get("local_tool") not in catalog for row in skills.values() if "local_tool" in row):
        raise ValueError("skill policy references a tool outside the catalogue")
    return catalog, skills, activation, views


def row_from_source(name, view, catalog, skills, activation):
    external = name in catalog
    definition = catalog[name] if external else skills[name.split(":", 1)[1]]
    tool = activation.get(name, {})
    revision = view.get("revision") if external else view["sha256"]
    paths = [PROBE_SOURCES[name]] if name in PROBE_SOURCES else []
    paths.extend(INTAKE_SOURCES.get(name, ()))
    evidence_inputs = definition.get("evidence_inputs", [])
    if not isinstance(evidence_inputs, list) or any(not isinstance(path, str) for path in evidence_inputs):
        raise ValueError(f"invalid evidence inputs for {name}")
    if len(set(evidence_inputs)) != len(evidence_inputs):
        raise ValueError(f"duplicate evidence input for {name}")
    paths.extend(evidence_inputs)
    if tool.get("lock"):
        paths.extend([tool["lock"], tool["test"], "activation/activate.sh"])
    inputs = {path: hashlib.sha256(control.safe_path(path).read_bytes()).hexdigest() for path in paths}
    tags = [definition["category"]] if external else definition["layers"] + definition.get("intents", [])
    priority = QUALIFICATION_PRIORITY.get(name)
    candidate = None
    if priority:
        rank, relevance, cost, verification = priority
        candidate = {"priority": rank, "relevance_and_overlap": relevance, "cost": cost, "verification": verification}
    elif external and not external_approved(definition):
        candidate = {
            "priority": CATEGORY_PRIORITY.get(definition["category"], 10),
            "relevance_and_overlap": f"{definition['category']} catalogue; overlap still needs review",
            "cost": "unreviewed", "verification": "deferred behind the requested local qualification batch",
        }
    return {
        "id": name, "kind": view["kind"], "source": view["source"], "revision": revision,
        "version": tool.get("version") or definition.get("version"),
        "state": view["state"], "capabilities": sorted(set(tags)),
        "indexed": True, "approved": external and external_approved(definition), "installed": None, "tested": False,
        "observation_binding": "missing",
        "review": view.get("review", {"instructions": "classified by the skill policy"}),
        "source_sha256": digest([definition, revision, tool, inputs]),
        "candidate": candidate,
        "test": {"status": "not-verified", "reason": "No local observation for these source inputs."},
    }


def external_approved(definition):
    return definition["status"] == "approved" and all(
        definition.get(key) == "approved" for key in ("license_review", "security_review", "commercial_review")
    )


def proof_sources_match(inputs, tracked):
    if not isinstance(inputs, dict) or not inputs or not inputs.keys() <= tracked:
        return False
    try:
        return all(hashlib.sha256(read_audit_file(control.ROOT, path)).hexdigest() == expected
                   for path, expected in inputs.items())
    except (ValueError, OSError):
        return False


def apply_observation(row, observation, same_environment, proof_matches=True):
    if not same_environment or observation["source_sha256"] != row["source_sha256"]:
        row["observation_binding"] = "source-mismatch" if same_environment else "foreign-environment"
        row["test"]["reason"] = "Observation belongs to a different environment or source revision."
        return
    if not proof_matches:
        row["observation_binding"] = "source-mismatch"
        row["test"]["reason"] = "Execution proof inputs no longer match the checkout."
        return
    status = observation["status"]
    if status not in TEST_STATUSES or type(observation.get("installed")) not in {bool, type(None)}:
        raise ValueError(f"invalid local observation for {row['id']}")
    if status in {"passed", "failed"} and not observation.get("evidence"):
        raise ValueError(f"missing execution evidence for {row['id']}")
    if status in {"blocked", "not-verified"} and not observation.get("reason"):
        raise ValueError(f"missing reason for {row['id']}")
    row["installed"] = observation.get("installed")
    row["tested"] = status in {"passed", "failed"}
    row["observation_binding"] = "matched"
    row["version"] = observation.get("version") or row["version"]
    row["test"] = {key: observation[key] for key in ("status", "reason", "evidence") if key in observation}
    row["capabilities"] = sorted(set(row["capabilities"] + observation.get("capabilities", [])))
    if "review" in observation:
        row["qualification_review"] = observation["review"]


def build(query="", state=None, capability=None, test_status=None, evidence_path=None):
    catalog, skills, activation, views = sources()
    rows = [row_from_source(name, view, catalog, skills, activation) for name, view in sorted(views.items())]
    registered_tools = activation.keys() | {item["local_tool"] for item in skills.values() if "local_tool" in item}
    ownership = control.read(control.ROOT / OWNERSHIP)["components"]
    suspended = {
        name.casefold(): policy["exclusive_owner"]
        for name, policy in ownership.items() if policy.get("codex_execution") == "SUSPENDED"
    }
    environment = None
    observations, proofs = {}, {}
    same_environment = False
    tracked, verified = set(), {}
    if evidence_path is not None:
        path = pathlib.Path(evidence_path).absolute()
        evidence = control._decode_json(read_audit_file(path.parent, path.name))
        if evidence["schema_version"] != 1:
            raise ValueError("unsupported local capability evidence schema")
        environment = evidence["environment"]
        observations = by_id(evidence["observations"])
        proofs = evidence.get("proofs", {})
        if observations.keys() - views.keys():
            raise ValueError("observation identifier absent from the catalogue")
        for observation in observations.values():
            if observation["status"] in {"passed", "failed"}:
                proof = proofs.get(observation.get("evidence"), {})
                if proof.get("status") != observation["status"]:
                    raise ValueError(f"execution proof missing or inconsistent for {observation['id']}")
        same_environment = environment["identity_sha256"] == environment_identity()
        environment = dict(environment, matches_current=same_environment)
        if same_environment and any(PROOF_SOURCE_KEYS.intersection(proof) for proof in proofs.values()):
            try:
                tracked = set(git(control.ROOT, "ls-files", "--cached", "-z").split("\0"))
            except (OSError, ValueError, subprocess.CalledProcessError):
                pass  # Source-bearing receipts remain unverified without a tracked checkout.
    for row in rows:
        row["registered"] = row["kind"] == "local-skill" or row["id"] in registered_tools
        owner = suspended.get(row["id"].rsplit("/", 1)[-1].casefold())
        if owner:
            row.update(observation_binding="ownership-restricted",
                       test={"status": "blocked", "reason": f"Execution is owned by {owner}."})
        elif row["id"] in observations:
            observation = observations[row["id"]]
            key = observation.get("evidence")
            proof = proofs.get(key, {})
            source_keys = PROOF_SOURCE_KEYS.intersection(proof)
            if (same_environment and observation["source_sha256"] == row["source_sha256"]
                    and source_keys and key not in verified):
                verified[key] = all(proof_sources_match(proof[field], tracked) for field in source_keys)
            apply_observation(row, observation, same_environment, verified.get(key, True))
    rows.sort(key=lambda row: ((row["candidate"] or {}).get("priority", 0), row["id"]))
    totals = {
        "indexed": len(rows), "tools": len(catalog), "skills": len(skills),
        "approved": sum(row["approved"] for row in rows),
        "installed": sum(row["installed"] is True for row in rows),
        "tested": sum(row["tested"] for row in rows),
        "passed": sum(row["test"]["status"] == "passed" for row in rows),
        "failed": sum(row["test"]["status"] == "failed" for row in rows),
        "blocked": sum(row["test"]["status"] == "blocked" for row in rows),
        "not_verified": sum(row["test"]["status"] == "not-verified" for row in rows),
    }
    matches = [
        row for row in rows
        if (not state or row["state"] == state)
        and (not test_status or row["test"]["status"] == test_status)
        and (not capability or any(capability.casefold() in tag.casefold() for tag in row["capabilities"]))
        and query.casefold() in f"{row['id']} {row['source']}".casefold()
    ]
    return {
        "schema_version": 1, "environment": environment,
        "evidence_file": str(evidence_path) if evidence_path is not None else None,
        "source_sha256": digest({row["id"]: row["source_sha256"] for row in rows}),
        "totals": totals, "matched": len(matches), "entries": matches,
    }
