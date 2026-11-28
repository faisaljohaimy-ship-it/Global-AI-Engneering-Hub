"""Central agent-team policy (GAIE layer L03): which specialist roles staff a build or an upgrade,
and how many of them may run at the same moment on a host.

`governance/policies/agent-team.json` names the twenty registry roles, the roster per intent, the
session limit and the admission model by work class, with the evidence behind every number (a file
in the tree, or an orchestrator observation the policy records with its UTC time). This module
loads it strictly (duplicate keys, unknown fields and out-of-range numbers are refused), resolves
the team and the concurrency for an intent and a host, admits one more agent of a work class or
refuses it, and checks a plan's staffing: every roster role is staffed or listed as omitted with a
reason, never more than the session limit, never an unknown role, never a reviewer that produced
the work it reviews.

    load_policy(path=None) -> validated policy
    validate(policy, registry=None) -> policy (AgentTeamError when it breaks a rule)
    team_for(intent, cpus=None) -> {"roles", "omitted", "policy_version", "policy_sha256", "concurrency"}
    team_record(intent) -> the deterministic team record a build or upgrade result carries
    admit(work_class, running, host=None) -> {"admit", "limit", "reason", ...}
    plan_waves(tasks, host=None) -> tasks with work classes, in waves admit() allows
    check_staffing(plan, intent=None) -> staffed and omitted roles with reasons
    role_card(role_id) -> owned paths, default grant and reviewer of one role

Work classes: `lean` (reading, reviewing, editing, targeted tests one at a time) runs up to the
session limit; `heavy` (full suites, builds with browsers, renders) runs up to agents_per_cpu x
CPUs and only below the load gate; a task with no acceptance, commands or declared class is heavy;
every class needs MemAvailable above its floor; a model rate-limit or usage-limit signal stops
launching, and work resumes at half the concurrency.

Standalone and standard library only: it is vendored beside the router into other projects. It
finds its policy and the role registry beside itself (vendored layout) or under the hub root, and
imports nothing else from engineering_os. A team here is a staffing plan: nothing in this module
starts an agent, calls a model or runs a command. admit() reads three host facts
(os.cpu_count, os.getloadavg, MemAvailable in /proc/meminfo or else free pages from os.sysconf)
unless the caller injects them; with neither memory source it refuses with "memory unknown".
SPDX-License-Identifier: MIT
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
POLICY_FILE = "governance/policies/agent-team.json"
REGISTRY_FILE = "governance/agent-roles.json"
IMPLEMENTATION = "engineering_os/agent_team.py"
# Measured host limit (swarm/phase2/README.md finding 2): editing the policy can lower it, never raise it.
HARD_SESSION_LIMIT = 20
MAX_BYTES = 1024 * 1024
RUNNERS = ("agent", "workflow")
CLASSES = ("lean", "heavy")
GATES = ("load", "memory")
CLASS_LIMITS = {"lean": "session_limit", "heavy": "min(session_limit, agents_per_cpu x cpus)"}
SUPPORTS = ("session_limit", "agents_per_cpu", "start", "workflow_runner", "load_gate", "memory_gate", "quota")
EVIDENCE_KINDS = ("measured", "policy", "documented", "observed")
READS = ("session_limit", "concurrency.agents_per_cpu", "concurrency.start", "concurrency.workflow_runner",
         "concurrency.classes", "rosters", "mandatory_roles", "review", "omission", "team_record")
CONCURRENCY_FIELDS = {"agents_per_cpu", "start", "workflow_runner", "classes", "load_gate", "memory_gate", "quota",
                      "measurement", "rule", "labels", "observed", "evidence"}
ADMIT_COMMAND = "python3 -m engineering_os.agent_team admit --class lean|heavy --running N"
SPECIALIST = "gaie-specialist"
MAX_TASKS = 256
FIELDS = {"schema_version", "policy_version", "implementation", "authority", "registry", "roles", "rosters",
          "intents_without_roster", "mandatory_roles", "session_limit", "concurrency", "waves", "omission", "review",
          "consumers", "declared_vs_enforced"}
_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_VERSION = re.compile(r"^(?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d{0,3})$")
_REL = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@+-]*(?:/[A-Za-z0-9_.@+-]+)*$")
_TEST = re.compile(r"^tests\.test_\w+\.[A-Z]\w*\.test_\w+$")
_OBSERVER = re.compile(r"^orchestrator-observed-\d{4}-\d{2}-\d{2}$")
_UTC = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z"
_AT = re.compile(rf"^{_UTC}(?:/{_UTC})?$")
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$")


class AgentTeamError(ValueError):
    """The policy, the registry or a plan breaks the agent-team rules."""


class PolicyNotInstalled(AgentTeamError):
    """Neither the vendored copy nor the hub layout has the file (an older install); a caller may degrade."""


class NoStandingTeam(AgentTeamError):
    """The intent is listed in intents_without_roster: it keeps its own sizing and has no standing team."""


def _need(condition, message):
    if not condition:
        raise AgentTeamError(message)


def _pairs(rows):
    result = {}
    for key, value in rows:
        _need(key not in result, f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _refuse_constant(name):
    raise AgentTeamError(f"invalid JSON number {name}")


def _strict_json(text):
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_refuse_constant)
    except json.JSONDecodeError as error:
        raise AgentTeamError(f"invalid JSON: {error.msg} at line {error.lineno}") from None
    except RecursionError:  # review RT-3: a deeply nested plan file crashed the checker
        raise AgentTeamError("invalid JSON: nested too deeply") from None


def _read(path):
    path = pathlib.Path(path)
    _need(path.is_file(), f"not found: {path}")
    _need(path.stat().st_size <= MAX_BYTES, f"{path.name}: larger than {MAX_BYTES} bytes")
    return _strict_json(path.read_text(encoding="utf-8"))


def _first(beside, hub_relative):
    for candidate in (HERE / beside, ROOT / hub_relative):
        if candidate.is_file():
            return candidate
    raise PolicyNotInstalled(f"{beside} is not installed beside {HERE.name}/ or at {hub_relative}")


def digest(value):
    """SHA-256 of canonical JSON (sorted keys, no whitespace), the form the hub uses for receipts."""
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _int(value, name, low, high):
    _need(isinstance(value, int) and not isinstance(value, bool) and low <= value <= high,
          f"{name}: an integer from {low} to {high}")
    return value


def _text(value, name, limit=600):
    _need(isinstance(value, str) and value.strip() and len(value) <= limit, f"{name}: text of 1-{limit} characters")
    return value


def _ids(value, name, *, limit=HARD_SESSION_LIMIT, empty=False):
    _need(isinstance(value, list) and (empty or value) and len(value) <= limit,
          f"{name}: a list of {'0' if empty else '1'}-{limit} role ids")
    _need(all(isinstance(item, str) and _ID.match(item) for item in value), f"{name}: role ids are lowercase slugs")
    _need(len(set(value)) == len(value), f"{name}: duplicate role id")
    return value


def _keys(value, name, keys):
    _need(isinstance(value, dict) and set(value) == set(keys), f"{name}: needs exactly {', '.join(sorted(keys))}")
    return value


# ---------------------------------------------------------------- registry

def load_registry(path=None):
    """The role registry: governance/agent-roles.json in the hub, agent-roles.json beside a vendored copy."""
    document = _read(path if path is not None else _first("agent-roles.json", REGISTRY_FILE))
    _need(isinstance(document, dict) and document.get("schema_version") == 1 and isinstance(document.get("roles"), list),
          "role registry: schema_version 1 with a roles list")
    seen = set()
    for role in document["roles"]:
        _need(isinstance(role, dict) and isinstance(role.get("id"), str) and _ID.match(role["id"]),
              "role registry: every role needs an id")
        _need(role["id"] not in seen, f"role registry: duplicate role {role['id']}")
        seen.add(role["id"])
        _need(isinstance(role.get("owns"), list) and isinstance(role.get("reviewer"), bool)
              and isinstance(role.get("default_grant"), dict), f"{role['id']}: owns, reviewer and default_grant")
    _need(0 < len(seen) <= HARD_SESSION_LIMIT, f"role registry: 1-{HARD_SESSION_LIMIT} roles")
    return document


def _registry(registry):
    return load_registry() if registry is None else registry if isinstance(registry, dict) else load_registry(registry)


# ---------------------------------------------------------------- policy

def _number(value, name, low, high):
    _need(isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high,
          f"{name}: a number from {low} to {high}")
    return value


def _observed(rows):
    """Orchestrator observations the policy cites: id, source, UTC time, the fact in words and its numbers."""
    _need(isinstance(rows, list) and 0 < len(rows) <= 32, "concurrency.observed: a list of 1-32 observations")
    seen = {}
    for row in rows:
        _need(isinstance(row, dict) and set(row) == {"id", "source", "at", "fact", "values"},
              "concurrency.observed: id, source, at, fact and values")
        _need(isinstance(row["id"], str) and _ID.match(row["id"]) and row["id"] not in seen,
              f"concurrency.observed: id {row['id']!r} is a unique slug")
        _need(isinstance(row["source"], str) and _OBSERVER.match(row["source"]),
              f"observed {row['id']}: source orchestrator-observed-YYYY-MM-DD")
        _need(isinstance(row["at"], str) and _AT.match(row["at"]),
              f"observed {row['id']}: at is a UTC time YYYY-MM-DDTHH:MMZ or an interval start/end")
        _text(row["fact"], f"observed {row['id']}: fact", 400)
        values = row["values"]
        _need(isinstance(values, dict) and 0 < len(values) <= 8, f"observed {row['id']}: 1-8 values")
        for key, value in values.items():
            _need(isinstance(key, str) and re.match(r"^[a-z][a-z0-9_]{0,39}$", key), f"observed {row['id']}: value name {key!r}")
            _number(value, f"observed {row['id']}.{key}", 0, 1_000_000)
        seen[row["id"]] = row
    return seen


def _evidence(rows, observed):
    _need(isinstance(rows, list) and rows, "concurrency.evidence: a non-empty list")
    for row in rows:
        _need(isinstance(row, dict) and row.get("kind") in EVIDENCE_KINDS,
              f"evidence: kind one of {', '.join(EVIDENCE_KINDS)}")
        _need(row.get("supports") in SUPPORTS, f"evidence: supports one of {', '.join(SUPPORTS)}")
        _need(("value" in row) != ("contains" in row), f"evidence {row.get('file') or row.get('observation')}: "
              "exactly one of value or contains")
        if "contains" in row:
            _text(row["contains"], "evidence: contains", 200)
        if row["kind"] == "observed":
            _need(set(row) <= {"supports", "kind", "observation", "key", "value", "contains"} and "observation" in row,
                  "observed evidence: supports, kind, observation and a key with value, or contains")
            _need(row["observation"] in observed, f"observed evidence: no observation {row['observation']!r}")
            if "value" in row:
                _need(isinstance(row.get("key"), str), f"observed evidence {row['observation']}: a value needs a key")
                _number(row["value"], f"observed evidence {row['observation']}", 0, 1_000_000)
            else:
                _need("key" not in row, f"observed evidence {row['observation']}: contains reads the fact, not a key")
            continue
        _need({"supports", "kind", "file"} <= set(row) and set(row) <= {"supports", "kind", "file", "pointer", "value", "contains"},
              "evidence: supports, kind, file and a pointer with value or contains")
        _need(isinstance(row["file"], str) and _REL.match(row["file"]) and ".." not in row["file"].split("/"),
              f"evidence: {row['file']!r} must be a relative path in the tree")
        if "value" in row:
            _need("pointer" in row and isinstance(row["value"], (int, float, bool, str)),
                  f"evidence {row['file']}: a value needs a pointer")
        if "pointer" in row:
            _need(isinstance(row["pointer"], list) and 0 < len(row["pointer"]) <= 8 and all(
                isinstance(part, str) or (isinstance(part, int) and not isinstance(part, bool) and part >= 0)
                for part in row["pointer"]), f"evidence {row['file']}: pointer of keys and indexes")
    for name in SUPPORTS:
        _need(any(row["supports"] == name for row in rows), f"concurrency.evidence: nothing supports {name}")
    _need(any(row["supports"] == "session_limit" and row["kind"] == "measured" for row in rows),
          "concurrency.evidence: the session limit needs a measured source")
    return rows


def _classes(classes):
    _keys(classes, "concurrency.classes", set(CLASSES))
    for name in CLASSES:
        row = classes[name]
        _keys(row, f"concurrency.classes.{name}", {"work", "limit", "gates"}
              | ({"markers", "suite_runners"} if name == "heavy" else set()))
        _text(row["work"], f"concurrency.classes.{name}.work", 300)
        _need(row["limit"] == CLASS_LIMITS[name], f"concurrency.classes.{name}.limit: {CLASS_LIMITS[name]}")
        gates = row["gates"]
        _need(isinstance(gates, list) and len(set(gates)) == len(gates) and set(gates) <= set(GATES),
              f"concurrency.classes.{name}.gates: a subset of {', '.join(GATES)}")
        _need("memory" in gates, f"concurrency.classes.{name}.gates: the memory gate applies to every class")
    _need("load" in classes["heavy"]["gates"], "concurrency.classes.heavy.gates: heavy work needs the load gate")
    markers = classes["heavy"]["markers"]
    _need(isinstance(markers, list) and 0 < len(markers) <= 32 and len(set(markers)) == len(markers) and all(
        isinstance(m, str) and re.match(r"^[a-z0-9][a-z0-9 ._-]{1,39}$", m) for m in markers),
          "concurrency.classes.heavy.markers: 1-32 distinct lowercase phrases")
    runners = classes["heavy"]["suite_runners"]
    _need(isinstance(runners, list) and 0 < len(runners) <= 8 and len(set(runners)) == len(runners) and all(
        isinstance(r, str) and re.match(r"^[a-z][a-z0-9_-]{1,39}$", r) for r in runners),
          "concurrency.classes.heavy.suite_runners: 1-8 distinct lowercase command names")
    return classes


def _gates(concurrency, limit):
    load = _keys(concurrency["load_gate"], "concurrency.load_gate", {"max_load1_per_cpu", "measure"})
    _number(load["max_load1_per_cpu"], "concurrency.load_gate.max_load1_per_cpu", 0.1, 16)
    _text(load["measure"], "concurrency.load_gate.measure", 300)
    memory = _keys(concurrency["memory_gate"], "concurrency.memory_gate", {"min_available_mib", "measure"})
    floors = _keys(memory["min_available_mib"], "concurrency.memory_gate.min_available_mib", set(CLASSES))
    for name in CLASSES:
        _int(floors[name], f"concurrency.memory_gate.min_available_mib.{name}", 64, 1024 * 1024)
    _need(floors["heavy"] >= floors["lean"], "concurrency.memory_gate: the heavy floor is at least the lean floor")
    _text(memory["measure"], "concurrency.memory_gate.measure", 300)
    quota = _keys(concurrency["quota"], "concurrency.quota",
                  {"signals", "on_signal", "resume", "resume_divisor", "resume_minimum"})
    _need(isinstance(quota["signals"], list) and 0 < len(quota["signals"]) <= 16, "concurrency.quota.signals: 1-16 phrases")
    for signal in quota["signals"]:
        _text(signal, "concurrency.quota.signals", 80)
    _text(quota["on_signal"], "concurrency.quota.on_signal", 300)
    _text(quota["resume"], "concurrency.quota.resume", 300)
    _int(quota["resume_divisor"], "concurrency.quota.resume_divisor", 2, 8)
    _int(quota["resume_minimum"], "concurrency.quota.resume_minimum", 1, limit)
    _text(concurrency["measurement"], "concurrency.measurement", 400)
    _need("never start a model-backed agent" in concurrency["measurement"].lower(),
          "concurrency.measurement: says that no model-backed agent is started to test concurrency")


def validate(policy, registry=None):
    """Return the policy when it satisfies every rule; raise AgentTeamError otherwise.

    With a registry (a document or a path), the role list must equal the registry's ids in order and
    every role the registry flags as reviewer must be mandatory."""
    _need(isinstance(policy, dict), "agent-team policy: a JSON object")
    missing, extra = sorted(FIELDS - set(policy)), sorted(set(policy) - FIELDS)
    _need(not missing and not extra, f"agent-team policy: missing {missing}, unknown {extra}")
    _need(policy["schema_version"] == 1 and not isinstance(policy["schema_version"], bool), "schema_version: 1")
    _need(isinstance(policy["policy_version"], str) and _VERSION.match(policy["policy_version"]),
          "policy_version: MAJOR.MINOR.PATCH")
    _need(policy["implementation"] == IMPLEMENTATION, f"implementation: {IMPLEMENTATION}")
    _text(policy["authority"], "authority", 1000)
    _need(policy["registry"] == REGISTRY_FILE, f"registry: {REGISTRY_FILE}")
    roles = _ids(policy["roles"], "roles")
    limit = _int(policy["session_limit"], "session_limit", 1, HARD_SESSION_LIMIT)
    rosters = policy["rosters"]
    _need(isinstance(rosters, dict) and rosters, "rosters: at least one intent")
    mandatory = _ids(policy["mandatory_roles"], "mandatory_roles")
    _need(set(mandatory) <= set(roles), "mandatory_roles: every mandatory role is a policy role")
    for intent, roster in rosters.items():
        _need(isinstance(intent, str) and _ID.match(intent), f"rosters: intent {intent!r}")
        _ids(roster, f"rosters.{intent}", limit=limit)
        unknown = [rid for rid in roster if rid not in roles]
        _need(not unknown, f"rosters.{intent}: unknown role(s) {unknown}")
        _need(roster == [rid for rid in roles if rid in roster], f"rosters.{intent}: keep the registry order")
        _need(set(mandatory) <= set(roster), f"rosters.{intent}: missing mandatory role(s) {sorted(set(mandatory) - set(roster))}")
    without = policy["intents_without_roster"]
    _need(isinstance(without, dict) and all(isinstance(k, str) and _ID.match(k) for k in without),
          "intents_without_roster: intent -> reason")
    _need(not set(without) & set(rosters), "intents_without_roster: an intent has a roster or a reason, not both")
    for intent, reason in without.items():
        _text(reason, f"intents_without_roster.{intent}", 300)
    concurrency = _keys(policy["concurrency"], "concurrency", CONCURRENCY_FIELDS)
    _int(concurrency["agents_per_cpu"], "concurrency.agents_per_cpu", 1, 64)
    _int(concurrency["start"], "concurrency.start", 1, limit)
    runner = _keys(concurrency["workflow_runner"], "concurrency.workflow_runner", {"cap", "reserved_cpus"})
    _int(runner["cap"], "concurrency.workflow_runner.cap", 1, limit)
    _int(runner["reserved_cpus"], "concurrency.workflow_runner.reserved_cpus", 0, 64)
    _classes(concurrency["classes"])
    _gates(concurrency, limit)
    _text(concurrency["rule"], "concurrency.rule", 1400)
    labels = _keys(concurrency["labels"], "concurrency.labels", set(SUPPORTS))
    for name in SUPPORTS:
        _text(labels[name], f"concurrency.labels.{name}", 300)
    _evidence(concurrency["evidence"], _observed(concurrency["observed"]))
    for section, keys in (("waves", {"order", "size", "next", "implementation"}),
                          ("omission", {"rule", "default_reason", "implementation"})):
        for key in sorted(_keys(policy[section], section, keys)):
            _text(policy[section][key], f"{section}.{key}", 600)
    review = _keys(policy["review"], "review", {"rule", "testing_reviewers", "approvals", "implementation"})
    _text(review["rule"], "review.rule")
    _text(review["implementation"], "review.implementation")
    testers = _ids(review["testing_reviewers"], "review.testing_reviewers")
    _need(len(testers) >= 2 and set(testers) <= set(roles),
          "review.testing_reviewers: two or more policy roles, so a producer can always be reviewed by another")
    _need(review["approvals"] == ["testing", "security", "release"], "review.approvals: testing, security, release")
    consumers = policy["consumers"]
    _need(isinstance(consumers, list) and len(consumers) <= 32, "consumers: a list")
    for row in consumers:
        _need(isinstance(row, dict) and set(row) == {"file", "reads"} and isinstance(row["file"], str)
              and _REL.match(row["file"]) and isinstance(row["reads"], list) and row["reads"]
              and all(item in READS for item in row["reads"]), f"consumers: file and reads ({', '.join(READS)})")
    split = _keys(policy["declared_vs_enforced"], "declared_vs_enforced", {"enforced_in_ci", "declared_only"})
    _need(isinstance(split["enforced_in_ci"], list) and split["enforced_in_ci"], "declared_vs_enforced.enforced_in_ci: a list")
    for row in split["enforced_in_ci"]:
        _need(isinstance(row, dict) and set(row) == {"claim", "tests"} and isinstance(row["tests"], list) and row["tests"]
              and all(isinstance(t, str) and _TEST.match(t) for t in row["tests"]),
              "enforced_in_ci: claim and tests named tests.<module>.<Class>.<test_method>")
        _text(row["claim"], "enforced_in_ci.claim", 300)
    _need(isinstance(split["declared_only"], list) and split["declared_only"], "declared_vs_enforced.declared_only: a list")
    for row in split["declared_only"]:
        _need(isinstance(row, dict) and set(row) == {"claim", "why"}, "declared_only: claim and why")
        _text(row["claim"], "declared_only.claim", 300)
        _text(row["why"], "declared_only.why", 600)
    if registry is not None:
        document = _registry(registry)
        ids = [role["id"] for role in document["roles"]]
        _need(roles == ids, "roles: the policy's role list differs from the registry (same ids, same order)")
        flagged = sorted(role["id"] for role in document["roles"] if role["reviewer"])
        _need(set(flagged) <= set(mandatory), f"mandatory_roles: the registry's reviewer role(s) {flagged} must be mandatory")
    return policy


def load_policy(path=None):
    """Read and validate the agent-team policy (beside this file when vendored, else under the hub root)."""
    return validate(_read(path if path is not None else _first("agent-team.json", POLICY_FILE)))


def _policy(policy):
    return load_policy() if policy is None else validate(policy) if isinstance(policy, dict) else load_policy(policy)


# ---------------------------------------------------------------- team and concurrency

def _quota(quota, policy, bound=None):
    """None (no signal), {"state": "stopped"} or {"state": "resumed", "running_at_signal": n}.

    `bound` is the most agents that could run together on this runner (the session limit, or the
    workflow runner's own limit when it is lower): a larger count at the signal is bad input."""
    if quota is None:
        return None
    _need(isinstance(quota, dict) and quota.get("state") in ("stopped", "resumed"),
          "quota: None, {state: stopped} or {state: resumed, running_at_signal: N}")
    if quota["state"] == "stopped":
        _need(set(quota) == {"state"}, "quota: a stopped state has no other field")
        return {"state": "stopped"}
    _need(set(quota) == {"state", "running_at_signal"}, "quota: a resumed state names running_at_signal")
    # no session runs more than session_limit agents, and no runner more than its own limit, so a larger count
    # at the signal is bad input, not "resume at half of it" (review RT-2: the workflow runner took 20 on 4 CPUs)
    limit = policy["session_limit"] if bound is None else min(bound, policy["session_limit"])
    at = _int(quota["running_at_signal"], "quota.running_at_signal", 0, limit)
    rules = policy["concurrency"]["quota"]
    return {"state": "resumed", "running_at_signal": at,
            "limit": max(rules["resume_minimum"], at // rules["resume_divisor"])}


def class_limits(cpus, *, runner="agent", quota=None, policy=None):
    """Per-class limits on a host with `cpus` CPUs (policy arithmetic; the gates are applied by admit)."""
    policy = _policy(policy)
    _int(cpus, "cpus", 1, 4096)
    _need(runner in RUNNERS, f"runner: one of {', '.join(RUNNERS)}")
    rules, limit = policy["concurrency"], policy["session_limit"]
    if runner == "workflow":
        spare = cpus - rules["workflow_runner"]["reserved_cpus"]
        _need(spare >= 1, f"the workflow runner's documented cap is not positive on {cpus} CPU(s)")
        tool = min(rules["workflow_runner"]["cap"], spare)
    else:
        tool = limit  # the Agent tool accepted 20 and refused calls past the twentieth
    total = min(limit, tool)
    heavy = min(total, cpus * rules["agents_per_cpu"])
    state = _quota(quota, policy, total)
    if state is not None:
        total = 0 if state["state"] == "stopped" else min(total, state["limit"])
        heavy = min(heavy, total)
    return {"lean": total, "heavy": heavy, "total": total, "tool_limit": tool, "session_limit": limit,
            "cpus": cpus, "runner": runner, "quota": state}


def concurrency(cpus=None, *, runner="agent", policy=None):
    """How many agents may run at the same moment on a host with `cpus` CPUs, per work class.

    `effective` is the heavy cap: the orchestrator's development lanes run full suites."""
    policy = _policy(policy)
    cpus = (os.cpu_count() or 1) if cpus is None else cpus
    limits = class_limits(cpus, runner=runner, policy=policy)
    rules = policy["concurrency"]
    host_cap = min(policy["session_limit"], cpus * rules["agents_per_cpu"])
    spare = cpus - rules["workflow_runner"]["reserved_cpus"]
    workflow = min(rules["workflow_runner"]["cap"], spare) if spare >= 1 else None
    effective = limits["heavy"]
    return {"session_limit": policy["session_limit"], "effective": effective, "start": min(rules["start"], effective),
            "workflow_runner": workflow, "host_cap": host_cap, "cpus": cpus, "agents_per_cpu": rules["agents_per_cpu"],
            "runner": runner, "classes": {"lean": limits["lean"], "heavy": limits["heavy"]}, "rule": rules["rule"],
            "basis": "policy numbers and the CPU count; nothing was started"}


def class_rules(policy=None):
    """The admission rules per work class as policy numbers, with no host fact: what a plan carries."""
    policy = _policy(policy)
    rules, limit = policy["concurrency"], policy["session_limit"]
    floors = rules["memory_gate"]["min_available_mib"]
    runner = rules["workflow_runner"]
    return {"session_limit": limit,
            "lean": {"work": rules["classes"]["lean"]["work"], "limit": limit,
                     "min_available_mib": floors["lean"]},
            "heavy": {"work": rules["classes"]["heavy"]["work"],
                      "limit": f"min({limit}, {rules['agents_per_cpu']} x cpus)",
                      "agents_per_cpu": rules["agents_per_cpu"],
                      "max_load1_per_cpu": rules["load_gate"]["max_load1_per_cpu"],
                      "min_available_mib": floors["heavy"]},
            "workflow_runner": f"min({runner['cap']}, cpus - {runner['reserved_cpus']})",
            "quota": {"on_signal": rules["quota"]["on_signal"], "resume_divisor": rules["quota"]["resume_divisor"],
                      "resume_minimum": rules["quota"]["resume_minimum"]},
            "admit": ADMIT_COMMAND}


def _meminfo(path="/proc/meminfo"):
    try:
        with open(path, encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    fields = line.split()
                    if len(fields) == 3 and fields[2] == "kB" and fields[1].isdigit():
                        return int(fields[1]) // 1024
    except (OSError, UnicodeDecodeError):
        return None
    return None


def _sysconf_mib():
    """Free physical memory in MiB from os.sysconf, where the platform has SC_AVPHYS_PAGES (not macOS or
    Windows). It counts free pages only, so it is a lower bound of MemAvailable: the gate can only err closed."""
    try:
        pages, size = os.sysconf("SC_AVPHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        return None
    if not (isinstance(pages, int) and isinstance(size, int) and pages >= 0 and size > 0):
        return None
    return pages * size // (1024 * 1024)


MEMORY_HOW = {"meminfo": "MemAvailable in /proc/meminfo",
              "sysconf": "free physical pages from os.sysconf (SC_AVPHYS_PAGES x SC_PAGE_SIZE), a lower bound of MemAvailable",
              None: "memory unknown: no /proc/meminfo and no os.sysconf SC_AVPHYS_PAGES"}
MEMORY_UNKNOWN = ("memory gate: memory unknown (MemAvailable is not measurable: no /proc/meminfo and no os.sysconf "
                  "SC_AVPHYS_PAGES on this host); no agent of any class is admitted")
HOST_KEYS = {"cpus", "load1", "mem_available_mib"}


def host_facts(host=None):
    """The three facts admit() uses. Injected (tests, a caller that measured them) or measured here.

    A fact that cannot be measured is None, and the gate that needs it stays closed."""
    if host is not None:
        _need(isinstance(host, dict) and HOST_KEYS <= set(host) <= HOST_KEYS | {"source", "how"},
              f"host: {', '.join(sorted(HOST_KEYS))}")
        _int(host["cpus"], "host.cpus", 1, 4096)
        if host["load1"] is not None:
            _number(host["load1"], "host.load1", 0, 100_000)
        if host["mem_available_mib"] is not None:
            _int(host["mem_available_mib"], "host.mem_available_mib", 0, 1 << 40)
        return {"cpus": host["cpus"], "load1": host["load1"], "mem_available_mib": host["mem_available_mib"],
                "source": "injected"}
    try:
        load1 = round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):
        load1 = None
    memory, source = _meminfo(), "meminfo"
    if memory is None:
        memory, source = _sysconf_mib(), "sysconf"
    if memory is None:
        source = None
    return {"cpus": os.cpu_count() or 1, "load1": load1, "mem_available_mib": memory, "source": "measured",
            "how": f"os.cpu_count(), os.getloadavg()[0], {MEMORY_HOW[source]}"}


def _running(running):
    """`running` is the number of agents running now (all counted as heavy for a heavy admission),
    or {"lean": a, "heavy": b}."""
    if isinstance(running, dict):
        _need(set(running) == set(CLASSES), "running: {lean: N, heavy: N}")
        lean = _int(running["lean"], "running.lean", 0, 4096)
        heavy = _int(running["heavy"], "running.heavy", 0, 4096)
        return {"total": lean + heavy, "heavy": heavy}
    total = _int(running, "running", 0, 4096)
    return {"total": total, "heavy": total}


def admit(work_class, running, host=None, *, quota=None, runner="agent", policy=None):
    """May one more agent of `work_class` start now? {"admit", "limit", "reason", ...}; fails closed.

    Refused: a quota stop, a full session (all classes, the runner's own limit), a full heavy cap,
    a 1-minute load at or above the load gate (heavy), MemAvailable below the class floor or not
    measurable. An unknown class, a bad count or a bad host fact raises AgentTeamError."""
    policy = _policy(policy)
    _need(work_class in CLASSES, f"work class {work_class!r}: one of {', '.join(CLASSES)}")
    counts = _running(running)
    facts = host_facts(host)
    limits = class_limits(facts["cpus"], runner=runner, quota=quota, policy=policy)
    rules = policy["concurrency"]
    limit = limits[work_class]
    gates = {}
    if "load" in rules["classes"][work_class]["gates"]:
        ceiling = round(rules["load_gate"]["max_load1_per_cpu"] * facts["cpus"], 2)
        gates["load"] = {"ceiling": ceiling, "load1": facts["load1"],
                         "open": facts["load1"] is not None and facts["load1"] < ceiling}
    floor = rules["memory_gate"]["min_available_mib"][work_class]
    gates["memory"] = {"floor_mib": floor, "available_mib": facts["mem_available_mib"],
                       "open": facts["mem_available_mib"] is not None and facts["mem_available_mib"] >= floor}
    state = limits["quota"]
    if state is not None and state["state"] == "stopped":
        reason = "quota: a rate-limit or usage-limit signal is active; stop launching and let running agents finish"
    elif counts["total"] >= limits["total"]:
        reason = (f"session: {counts['total']} agents running, limit {limits['total']} "
                  f"(session {limits['session_limit']}, {runner} runner {limits['tool_limit']}"
                  + (f", resumed at half: {state['limit']}" if state else "") + ")")
    elif work_class == "heavy" and counts["heavy"] >= limit:
        reason = f"heavy cap: {counts['heavy']} heavy agents running, limit {limit} ({rules['agents_per_cpu']} x {facts['cpus']} CPUs)"
    elif "load" in gates and not gates["load"]["open"]:
        reason = ("load gate: the 1-minute load average is not measurable" if facts["load1"] is None else
                  f"load gate: 1-minute load {facts['load1']} is at or above {gates['load']['ceiling']} "
                  f"({rules['load_gate']['max_load1_per_cpu']} x {facts['cpus']} CPUs)")
    elif not gates["memory"]["open"]:
        reason = (MEMORY_UNKNOWN if facts["mem_available_mib"] is None else
                  f"memory gate: MemAvailable {facts['mem_available_mib']} MiB is below the {work_class} floor {floor} MiB")
    else:
        reason = None
    admitted = reason is None
    if admitted:
        reason = (f"{work_class}: {counts['total']} running of {limits['total']}"
                  + (f", {counts['heavy']} heavy of {limits['heavy']}" if work_class == "heavy" else "")
                  + ", gates open")
    return {"admit": admitted, "limit": limit, "reason": reason, "work_class": work_class, "running": counts,
            "limits": {"lean": limits["lean"], "heavy": limits["heavy"], "total": limits["total"],
                       "tool_limit": limits["tool_limit"]}, "gates": gates, "quota": state, "host": facts,
            "runner": runner, "policy_version": policy["policy_version"],
            "basis": "admission check from host facts and the agent-team policy; nothing was started"}


UNKNOWN_WORK = "no acceptance, commands or declared class: assumed heavy (its work is unknown)"
# One test target: a test module, file or id. A dotted id has a test_* or *_test segment
# (tests.test_router, tests.test_router.RouteTests); a file is test_*.py or *_test.py, optionally
# with ::node ids. A directory (tests/), a package (tests.unit) or a config file (pytest.ini) is not.
_TEST_SEGMENT = r"(?:test_[\w-]*|[\w-]*_test)"
_TEST_TARGET = re.compile(r"^(?:(?:[a-z_][\w-]*\.)*" + _TEST_SEGMENT + r"(?:\.[\w-]+)*"
                          r"|(?:[\w.-]+/)*" + _TEST_SEGMENT + r"\.py(?:::\S+)?)$")
_COMMAND_END = re.compile(r"[\n;&|]")
# Runner options whose next word is their value, not a test target (pytest, unittest).
_VALUE_OPTIONS = frozenset((
    "-c", "-k", "-m", "-n", "-o", "-p", "-w", "--rootdir", "--confcutdir", "--maxfail", "--deselect", "--ignore",
    "--ignore-glob", "--tb", "--durations", "--basetemp", "--log-level", "--junitxml", "--junit-xml", "--cov",
    "--cov-report", "--timeout", "--dist", "--count", "--reruns", "--randomly-seed"))
# A shell redirection: 2>, >, >>, <, 2>&1 (split at & by _COMMAND_END), >out.log.
_REDIRECT = re.compile(r"^\d*(?:>>?|<)")


def _bare_runner(text, runners):
    """A suite runner (unittest, pytest) runs the whole suite it discovers unless every word it is
    given names a test target: a directory, a package, a config file or a discovery word among the
    targets still runs everything below it, so one test id beside them does not make the command lean."""
    for runner in runners:
        for match in re.finditer(r"(?<![a-z0-9_.-])" + re.escape(runner) + r"(?![\w.])", text):
            words = [word.strip("\"'()") for word in _COMMAND_END.split(text[match.end():], 1)[0].split()]
            targets, others, skip = 0, [], False
            for word in words:
                if skip:
                    skip = False
                    continue
                if _REDIRECT.match(word):
                    skip = _REDIRECT.fullmatch(word) is not None  # "> out.log": the next word is the file
                    continue
                if word.startswith("-"):
                    skip = word in _VALUE_OPTIONS  # "-k router": the value is not a target; "--cov=x" is one word
                    continue
                if word and _TEST_TARGET.match(word):
                    targets += 1
                elif word:
                    others.append(word)
            if not targets:
                return f"{runner!r} with no test id (a whole suite)"
            if others:
                return f"{runner!r} with {others[0]!r}, which is not a test id (it discovers a suite)"
    return None


def classify(task, policy=None):
    """(work class, reason) of one task: heavy when its acceptance or commands run a full suite, a build
    with browsers or a render; a declared class can raise lean to heavy, never lower heavy to lean.

    Fails closed: a task that names no acceptance, no commands and no class (an orchestrator
    development lane, for example) is heavy, so its wave stays within the heavy cap."""
    policy = _policy(policy)
    _need(isinstance(task, dict), "task: a JSON object")
    declared = task.get("work_class")
    _need(declared is None or declared in CLASSES, f"task {task.get('id')}: work_class one of {', '.join(CLASSES)}")
    texts = []
    for key in ("acceptance", "commands"):
        value = task.get(key)
        if value is None:
            continue
        rows = [value] if isinstance(value, str) else value
        _need(isinstance(rows, list) and all(isinstance(row, str) and len(row) <= 2000 for row in rows),
              f"task {task.get('id')}: {key} is text or a list of text")
        texts += rows
    text = "\n".join(texts).lower()
    heavy = policy["concurrency"]["classes"]["heavy"]
    found = next((repr(marker) for marker in heavy["markers"]
                  if re.search(r"(?<![a-z0-9])" + re.escape(marker), text)), None) or _bare_runner(text, heavy["suite_runners"])
    if declared == "heavy":
        return "heavy", "declared heavy"
    if found:
        return "heavy", (f"declared lean, but its acceptance runs {found}" if declared == "lean"
                         else f"its acceptance runs {found}")
    if declared == "lean":
        return "lean", "declared lean"
    if not text.strip():
        return "heavy", UNKNOWN_WORK
    return "lean", "no full suite, browser build or render in its acceptance"


def plan_waves(tasks, host=None, *, quota=None, runner="agent", policy=None):
    """Assign each task a work class and order the tasks in waves that admit() allows on this host.

    Tasks are {"id", "depends_on"?, "work_class"?, "acceptance"?, "commands"?}; a task joins a wave
    only after every task it depends on. The host facts are one snapshot: admit() is run again on
    the live host before each launch. Tasks no wave can admit are returned as blocked with the reason."""
    policy = _policy(policy)
    _need(isinstance(tasks, list) and 0 < len(tasks) <= MAX_TASKS, f"tasks: a list of 1-{MAX_TASKS} tasks")
    ids, order = set(), []
    for task in tasks:
        _need(isinstance(task, dict) and isinstance(task.get("id"), str) and _TASK_ID.match(task["id"]),
              "tasks: every task has an id")
        _need(task["id"] not in ids, f"tasks: duplicate id {task['id']!r}")
        ids.add(task["id"])
        order.append(task)
    classes, needs = {}, {}
    for task in order:
        depends = task.get("depends_on") or []
        _need(isinstance(depends, list) and all(isinstance(d, str) for d in depends),
              f"task {task['id']}: depends_on is a list of ids")
        unknown = sorted(set(depends) - ids)
        _need(not unknown, f"task {task['id']}: depends on unknown task(s) {unknown}")
        _need(task["id"] not in depends, f"task {task['id']}: depends on itself")
        needs[task["id"]] = set(depends)
        work, why = classify(task, policy)
        classes[task["id"]] = {"class": work, "reason": why}
    facts = host_facts(host)
    limits = class_limits(facts["cpus"], runner=runner, quota=quota, policy=policy)
    waves, done, remaining, blocked = [], set(), list(order), []
    while remaining:
        wave, counts, refusals = [], {"lean": 0, "heavy": 0}, {}
        for task in remaining:
            if not needs[task["id"]] <= done:
                continue
            work = classes[task["id"]]["class"]
            decision = admit(work, dict(counts), facts, quota=quota, runner=runner, policy=policy)
            if decision["admit"]:
                wave.append(task["id"])
                counts[work] += 1
            else:
                refusals[task["id"]] = decision["reason"]
        if not wave:
            _need(refusals, "tasks: a dependency cycle leaves no task ready "
                  f"({', '.join(sorted(t['id'] for t in remaining))})")
            for task in remaining:
                reason = refusals.get(task["id"]) or "waits for a blocked task it depends on"
                blocked.append({"id": task["id"], "class": classes[task["id"]]["class"], "reason": reason})
            break
        waves.append({"tasks": wave, "lean": counts["lean"], "heavy": counts["heavy"]})
        done |= set(wave)
        remaining = [task for task in remaining if task["id"] not in done]
    return {"waves": waves, "classes": classes, "blocked": blocked,
            "limits": {"lean": limits["lean"], "heavy": limits["heavy"], "total": limits["total"]},
            "host": facts, "quota": limits["quota"], "runner": runner, "policy_version": policy["policy_version"],
            "rule": "Run admit() on the live host before each launch; a wave is an upper bound, not an order to start.",
            "basis": "wave plan from host facts and the agent-team policy; nothing was started"}


def team_for(intent, cpus=None, *, runner="agent", policy=None, registry=None):
    """The standing team of an intent: roster roles, registry roles left out with a reason, concurrency."""
    policy = validate(_policy(policy), _registry(registry))
    if intent not in policy["rosters"]:
        reason = policy["intents_without_roster"].get(intent)
        _need(reason is not None, f"intent {intent!r} is not in the agent-team policy")
        raise NoStandingTeam(f"{intent}: no standing team. {reason}")
    roster = policy["rosters"][intent]
    version = policy["policy_version"]
    omitted = [{"role": rid, "reason": f"not in the {intent} roster of agent-team policy {version}"}
               for rid in policy["roles"] if rid not in roster]
    return {"intent": intent, "roles": list(roster), "size": len(roster), "omitted": omitted,
            "mandatory": list(policy["mandatory_roles"]), "policy_version": version, "policy_sha256": digest(policy),
            "concurrency": concurrency(cpus, runner=runner, policy=policy), "classes": class_rules(policy),
            "waves": policy["waves"]["size"], "basis": "staffing plan from the agent-team policy; no agent was started"}


RECORD_FIELDS = {"intent", "status", "roles", "omitted", "mandatory", "reviewers", "session_limit", "policy_file",
                 "policy_version", "policy_sha256", "concurrency", "spawn", "basis"}


def team_record(intent, *, policy=None, registry=None):
    """The team record a build or upgrade result carries: roles staffed, roles omitted with a reason,
    each role's reviewer, the policy version and digest, and the concurrency per work class.

    Deterministic: it holds policy numbers only, never a host fact. An intent without a roster gets
    status no-roster and every registry role omitted with the policy's reason; an intent the policy
    does not name, or a broken policy, raises AgentTeamError."""
    document = _registry(registry)
    policy = validate(_policy(policy), document)
    _need(isinstance(intent, str), "intent: a string")
    try:
        team = team_for(intent, 1, policy=policy, registry=document)
        status, roles, omitted, mandatory = "staffed", team["roles"], team["omitted"], team["mandatory"]
    except NoStandingTeam as error:
        status, roles, mandatory = "no-roster", [], []
        omitted = [{"role": rid, "reason": str(error)} for rid in policy["roles"]]
    record = {"intent": intent, "status": status, "roles": list(roles), "omitted": omitted, "mandatory": list(mandatory),
              "reviewers": {rid: reviewer_for(rid, policy=policy, registry=document) for rid in roles},
              "session_limit": policy["session_limit"], "policy_file": POLICY_FILE,
              "policy_version": policy["policy_version"], "policy_sha256": digest(policy),
              "concurrency": class_rules(policy),
              "spawn": {"agent_type": SPECIALIST, "admit": ADMIT_COMMAND,
                        "rule": "Start each staffed role as a gaie-specialist agent only when admit allows its work class; "
                                "start its reviewer after it, never the role itself."},
              "basis": "staffing record from the agent-team policy; no agent was started"}
    return check_team_record(record, policy=policy, registry=document)


def check_team_record(record, *, policy=None, registry=None):
    """Return a team record when it matches the current policy; raise AgentTeamError otherwise.

    Refused: unknown fields, more roles than the session limit, an unknown or repeated role (staffed or
    omitted), a role outside the intent's roster, a registry role neither staffed nor omitted with a
    reason, a role reviewing itself, a reviewer other than the one reviewer_for() names, and a policy
    version, digest or concurrency that differs from the policy."""
    document = _registry(registry)
    policy = validate(_policy(policy), document)
    _need(isinstance(record, dict) and set(record) == RECORD_FIELDS,
          f"team record: exactly {', '.join(sorted(RECORD_FIELDS))}")
    intent, roles = record["intent"], record["roles"]
    _need(isinstance(intent, str), "team record: intent is a string")  # review RT-3: a list or dict raised TypeError
    _need(intent in policy["rosters"] or intent in policy["intents_without_roster"],
          f"team record: intent {intent!r} is not in the agent-team policy")
    _need(isinstance(roles, list) and len(roles) <= policy["session_limit"],
          f"team record: at most {policy['session_limit']} roles (session limit)")
    _ids(roles, "team record roles", limit=policy["session_limit"], empty=True)
    known = [role["id"] for role in document["roles"]]
    unknown = sorted(set(roles) - set(known))
    _need(not unknown, f"team record: unknown role(s) {unknown}")
    if intent in policy["rosters"]:
        _need(record["status"] == "staffed" and roles, "team record: an intent with a roster is staffed")
        outside = [rid for rid in roles if rid not in policy["rosters"][intent]]
        _need(not outside, f"team record: role(s) {outside} are not in the {intent} roster")
        _need(record["mandatory"] == policy["mandatory_roles"] and set(record["mandatory"]) <= set(roles),
              "team record: every mandatory role is staffed")
    else:
        _need(record["status"] == "no-roster" and roles == [] and record["mandatory"] == [],
              f"team record: {intent} has no standing team")
    omitted = record["omitted"]
    _need(isinstance(omitted, list) and all(isinstance(row, dict) and set(row) == {"role", "reason"} for row in omitted),
          "team record: omitted is a list of {role, reason}")
    _ids([row["role"] for row in omitted], "team record omitted", empty=True)  # role ids before they are compared
    for row in omitted:
        _text(row["reason"], f"team record: omitted {row['role']} reason", 400)
    named = roles + [row["role"] for row in omitted]
    _need(sorted(named) == sorted(known) and len(set(named)) == len(named),
          "team record: every registry role is staffed or omitted with a reason, once")
    reviewers = record["reviewers"]
    _need(isinstance(reviewers, dict) and set(reviewers) == set(roles), "team record: one reviewer per staffed role")
    for rid, reviewer in reviewers.items():
        _need(isinstance(reviewer, str) and reviewer in known and reviewer != rid,
              f"team record: {rid} is reviewed by {reviewer!r}, not by itself")
        expected = reviewer_for(rid, policy=policy, registry=document)
        _need(reviewer == expected, f"team record: {rid} is reviewed by {reviewer!r}; the policy's review rule names {expected}")
    _need(record["session_limit"] == policy["session_limit"] and record["policy_file"] == POLICY_FILE,
          "team record: session limit and policy file of the current policy")
    _need((record["policy_version"], record["policy_sha256"]) == (policy["policy_version"], digest(policy)),
          "team record: policy version and digest differ from the current policy")
    _need(record["concurrency"] == class_rules(policy), "team record: concurrency differs from the policy's work classes")
    _need(isinstance(record["spawn"], dict) and record["spawn"].get("agent_type") == SPECIALIST
          and record["spawn"].get("admit") == ADMIT_COMMAND, "team record: spawn names the specialist and the admit command")
    return record


def reviewer_for(role_id, *, policy=None, registry=None):
    """The independent reviewer of a work item a role produced (the orchestrator's review rule)."""
    policy, document = _policy(policy), _registry(registry)
    ids = [role["id"] for role in document["roles"]]
    _need(role_id in ids, f"unknown role {role_id!r}")
    flagged = [role["id"] for role in document["roles"] if role["reviewer"] and role["id"] != role_id]
    if flagged:
        return flagged[0]
    others = [rid for rid in policy["review"]["testing_reviewers"] if rid != role_id and rid in ids]
    _need(others, f"{role_id}: no independent reviewer in the registry")
    return others[0]


def role_card(role_id, *, policy=None, registry=None):
    """What a specialist needs before it starts: owned paths, default grant, reviewer and rosters."""
    policy, document = _policy(policy), _registry(registry)
    validate(policy, document)
    role = next((row for row in document["roles"] if row["id"] == role_id), None)
    _need(role is not None, f"unknown role {role_id!r}")
    title = role.get("title")
    return {"role": role_id, "team": role.get("team"), "title": title.get("en") if isinstance(title, dict) else title,
            "owns": list(role["owns"]), "default_grant": role["default_grant"], "is_reviewer": role["reviewer"],
            "reviewer": reviewer_for(role_id, policy=policy, registry=document),
            "rosters": [intent for intent, roster in policy["rosters"].items() if role_id in roster],
            "policy_version": policy["policy_version"], "policy_sha256": digest(policy),
            "rule": "Write only inside the work item's paths, or inside owns when the work item names none; "
                    "never review your own work; hand it to the reviewer with changed paths and test receipts."}


# ---------------------------------------------------------------- staffing

def _plan_roles(plan, known):
    roles, items, reviewing = [], {}, {}
    for key in ("tasks", "agents"):
        rows = plan.get(key, [])
        _need(isinstance(rows, list), f"plan.{key}: a list")
        for row in rows:
            _need(isinstance(row, dict) and isinstance(row.get("role"), str), f"plan.{key}: every entry names a role")
            roles.append(row["role"])
            items.setdefault(row["role"], [])
            if key == "tasks":
                items[row["role"]].append(str(row.get("id")))
                review = row.get("review")
                if review is not None:
                    _need(isinstance(review, dict) and isinstance(review.get("reviewer"), str),
                          f"plan task {row.get('id')}: review names a reviewer")
                    _need(review["reviewer"] != row["role"],
                          f"plan task {row.get('id')}: the reviewer {review['reviewer']} produced the work item")
                    panel = review.get("panel") or {}
                    # review RT-3: a list panel raised AttributeError, a non-string member TypeError
                    _need(isinstance(panel, dict) and all(isinstance(rid, str) for rid in panel.values()),
                          f"plan task {row.get('id')}: review.panel maps seats to role ids")
                    for rid in {review["reviewer"], *panel.values()}:
                        roles.append(rid)
                        reviewing.setdefault(rid, set()).add(str(row.get("id")))
    listed = plan.get("roles", [])
    _need(isinstance(listed, list) and all(isinstance(rid, str) for rid in listed), "plan.roles: a list of role ids")
    roles += listed
    for rid in listed:
        items.setdefault(rid, [])
    unknown = sorted({rid for rid in roles if rid not in known})
    _need(not unknown, f"plan: unknown role(s) {unknown}")
    return items, reviewing


def check_staffing(plan, intent=None, *, policy=None, registry=None):
    """Staffed and omitted roles of a plan, each omitted role with a reason; fails closed.

    `plan` is an engineering_os.orchestrator plan (tasks and agents with roles) or a staffing record
    {"intent", "roles"}; an optional "omitted" list of {"role", "reason"} carries the planner's own
    reasons. Refused: more agents than the session limit, an unknown role, a role outside the intent's
    roster, a reviewer that produced its work item, a mandatory role that neither works nor reviews,
    and a policy whose roles differ from the registry."""
    _need(isinstance(plan, dict), "plan: a JSON object")
    document = _registry(registry)
    policy = validate(_policy(policy), document)
    intent = intent if intent is not None else plan.get("intent")
    _need(isinstance(intent, str), "plan: name the intent (for example build or upgrade)")
    team = team_for(intent, 1, policy=policy, registry=document)
    roster, limit = team["roles"], policy["session_limit"]
    items, reviewing = _plan_roles(plan, set(policy["roles"]))
    outside = [rid for rid in items if rid not in roster]
    _need(not outside, f"plan: role(s) {outside} are not in the {intent} roster")
    agents = len(plan["agents"]) if isinstance(plan.get("agents"), list) else len(items)
    _need(agents <= limit, f"plan: {agents} agents; the agent-team policy allows at most {limit} in one session")
    declared = {}
    rows = plan.get("omitted", [])
    _need(isinstance(rows, list), "plan.omitted: a list of {role, reason}")  # review RT-3: 3 or null raised TypeError
    for row in rows:
        _need(isinstance(row, dict) and set(row) == {"role", "reason"} and isinstance(row["role"], str)
              and row["role"] in roster,
              "plan.omitted: {role, reason} for a roster role")
        _need(row["role"] not in items, f"plan.omitted: {row['role']} has work in the plan")
        _need(row["role"] not in declared, f"plan.omitted: {row['role']} listed twice")
        declared[row["role"]] = _text(row["reason"], f"plan.omitted.{row['role']}", 300)
    staffed = [{"role": rid, "work_items": items[rid]} for rid in roster if rid in items]
    omitted = []
    for rid in roster:
        if rid in items:
            continue
        if rid in declared:
            reason = declared[rid]
        elif rid in reviewing:
            reason = (f"no work item of its own; reviews {len(reviewing[rid])} work item(s) as independent reviewer "
                      "or approval-panel member")
        else:
            reason = policy["omission"]["default_reason"]
        omitted.append({"role": rid, "reason": reason})
    for rid in policy["mandatory_roles"]:
        _need(rid in items or rid in reviewing,
              f"plan: mandatory role {rid} neither produces nor reviews any work item (independent review is mandatory)")
    omitted += team["omitted"]
    _need(len(staffed) + len(omitted) == len(policy["roles"]), "staffing: every registry role is staffed or omitted")
    return {"intent": intent, "policy_version": team["policy_version"], "policy_sha256": team["policy_sha256"],
            "session_limit": limit, "agents": agents, "staffed": staffed, "omitted": omitted,
            "counts": {"roles": len(policy["roles"]), "roster": len(roster), "staffed": len(staffed), "omitted": len(omitted)},
            "basis": "staffing check of a plan against the agent-team policy; nothing was started"}


# ---------------------------------------------------------------- evidence

def evidence_status(policy=None, root=ROOT):
    """Compare every cited evidence value with its source; files absent from a vendored copy are 'absent'.

    A file row reads the file in the tree; an observed row reads the observation the policy records."""
    policy = _policy(policy)
    root = pathlib.Path(root)
    observed = {row["id"]: row for row in policy["concurrency"]["observed"]}
    rows = []
    for row in policy["concurrency"]["evidence"]:
        if row["kind"] == "observed":
            source = observed[row["observation"]]
            result = {"supports": row["supports"], "observation": row["observation"], "source": source["source"],
                      "at": source["at"], "key": row.get("key")}
            if "value" in row:
                found = source["values"].get(row["key"])
                ok = found == row["value"] and type(found) is type(row["value"])
            else:
                found = ok = row["contains"] in source["fact"]
            rows.append(dict(result, status="ok" if ok else "mismatch", found=found))
            continue
        path = root / row["file"]
        result = {"supports": row["supports"], "file": row["file"], "pointer": row.get("pointer")}
        if not path.is_file():
            rows.append(dict(result, status="absent"))
            continue
        try:
            found = path.read_text(encoding="utf-8")
            if "pointer" in row:
                found = json.loads(found)
                for part in row["pointer"]:
                    found = found[part]
        except (ValueError, KeyError, IndexError, TypeError):
            rows.append(dict(result, status="mismatch", found="pointer does not resolve"))
            continue
        if "value" in row:
            ok = found == row["value"] and type(found) is type(row["value"])
        else:
            ok = isinstance(found, str) and row["contains"] in found
        rows.append(dict(result, status="ok" if ok else "mismatch", found=found if "value" in row else ok))
    return rows


# ---------------------------------------------------------------- command line

def _print(command, value, as_json):
    if as_json:
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return
    if command == "show":
        c = value["concurrency"]
        print(f"agent-team policy {value['policy_version']} (sha256 {value['policy_sha256'][:12]})")
        print(f"intent {value['intent']}: {value['size']} roles, {len(value['omitted'])} omitted, "
              f"mandatory {', '.join(value['mandatory'])}")
        workflow = "n/a" if c["workflow_runner"] is None else c["workflow_runner"]
        print(f"concurrency on {c['cpus']} CPU(s), {c['runner']} runner: session limit {c['session_limit']}, "
              f"effective {c['effective']}, start {c['start']}, workflow runner {workflow}")
        rules = value["classes"]
        print(f"work classes: lean up to {c['classes']['lean']}; heavy up to {c['classes']['heavy']} "
              f"while load1 < {rules['heavy']['max_load1_per_cpu']} x CPUs; MemAvailable floors "
              f"{rules['lean']['min_available_mib']}/{rules['heavy']['min_available_mib']} MiB; check with {ADMIT_COMMAND}")
        print("roles: " + ", ".join(value["roles"]))
        for row in value["omitted"]:
            print(f"omitted {row['role']}: {row['reason']}")
    elif command == "check":
        print(f"{value['intent']}: {value['counts']['staffed']} staffed, {value['counts']['omitted']} omitted, "
              f"{value['agents']} agents (limit {value['session_limit']}), policy {value['policy_version']}")
        for row in value["staffed"]:
            print(f"staffed {row['role']}: {len(row['work_items'])} work item(s)")
        for row in value["omitted"]:
            print(f"omitted {row['role']}: {row['reason']}")
    elif command == "admit":
        print(f"admit {value['work_class']}: {'yes' if value['admit'] else 'no'} (limit {value['limit']}, "
              f"{value['running']['total']} running): {value['reason']}")
    elif command == "role":
        print(f"{value['role']} (team {value['team']}): reviewer {value['reviewer']}, "
              f"max side effect {value['default_grant'].get('max_side_effect')}")
        print("owns: " + (", ".join(value["owns"]) or "nothing"))
    else:
        for row in value:
            where = row.get("file") or f"{row['source']} {row['observation']} at {row['at']}"
            print(f"{row['status']:8} {row['supports']:15} {where} {row.get('pointer') or row.get('key') or ''}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent_team", description="Central agent-team policy: team, concurrency, staffing.")
    parser.add_argument("--policy", help="policy file (default: beside this file or the hub's governance/policies)")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show", help="the standing team and concurrency of an intent")
    show.add_argument("--intent", default="build")
    show.add_argument("--cpus", type=int)
    show.add_argument("--runner", choices=RUNNERS, default="agent")
    check = commands.add_parser("check", help="staffing check of a plan JSON file")
    check.add_argument("plan")
    check.add_argument("--intent")
    role = commands.add_parser("role", help="owned paths, default grant and reviewer of one role")
    role.add_argument("role_id")
    commands.add_parser("evidence", help="compare every cited number with its evidence file")
    gate = commands.add_parser("admit", help="may one more agent of a work class start on this host now")
    gate.add_argument("--class", dest="work_class", required=True,
                      help="lean (reading, reviewing, editing, targeted tests) or heavy (full suites, browser builds, renders)")
    gate.add_argument("--running", type=int, default=0, help="agents running now (default 0)")
    gate.add_argument("--running-heavy", type=int, help="how many of them are heavy (default: all, for a heavy admission)")
    gate.add_argument("--runner", choices=RUNNERS, default="agent")
    signal = gate.add_mutually_exclusive_group()
    signal.add_argument("--quota-stopped", action="store_true", help="a rate-limit or usage-limit signal is active")
    signal.add_argument("--resume-from", type=int, metavar="N", help="the limit reset; N agents ran when the signal came")
    for sub in (show, check, role, gate, commands.choices["evidence"]):
        sub.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        policy = load_policy(args.policy)
        if args.command == "admit":
            running = args.running
            if args.running_heavy is not None:
                _need(0 <= args.running_heavy <= args.running, "--running-heavy: from 0 to --running")
                running = {"lean": args.running - args.running_heavy, "heavy": args.running_heavy}
            quota = ({"state": "stopped"} if args.quota_stopped else None if args.resume_from is None
                     else {"state": "resumed", "running_at_signal": args.resume_from})
            value = admit(args.work_class, running, quota=quota, runner=args.runner, policy=policy)
        elif args.command == "show":
            value = team_for(args.intent, args.cpus, runner=args.runner, policy=policy)
        elif args.command == "check":
            value = check_staffing(_read(args.plan), args.intent, policy=policy)
        elif args.command == "role":
            value = role_card(args.role_id, policy=policy)
        else:
            value = evidence_status(policy)
    except AgentTeamError as error:
        if args.command == "admit" and args.json:  # a caller parsing the answer reads a refusal, not a crash
            print(json.dumps({"admit": False, "limit": 0, "reason": f"refused: {error}"}, ensure_ascii=False))
        print(f"agent-team: {error}", file=sys.stderr)
        return 2
    _print(args.command, value, args.json)
    if args.command == "admit":
        return 0 if value["admit"] else 1
    return 1 if args.command == "evidence" and any(row["status"] == "mismatch" for row in value) else 0


if __name__ == "__main__":
    sys.exit(main())
