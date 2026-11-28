#!/usr/bin/env python3
"""Record docs/evidence/gaie-20-layers/agent-team-concurrency.json.

The file applies the admission model of governance/policies/agent-team.json (work classes, load
gate, memory floors, quota back-off) to three host facts this command measures (os.cpu_count,
os.getloadavg, MemAvailable in /proc/meminfo), and carries the orchestrator observations the
policy records. It starts no agent, calls no model and opens no network connection: concurrency
is never "tested" by starting agents.

    python3 scripts/agent_team_concurrency.py record [--out PATH]   measure this host, write the file
    python3 scripts/agent_team_concurrency.py check                 recompute from the recorded facts

`check` (and tests.test_agent_team.ConcurrencyEvidenceTests) recomputes every derived figure
from the recorded host facts and the current policy. It cannot re-measure a past snapshot, so it
takes the host facts as recorded: it cannot tell measured facts from invented ones.
SPDX-License-Identifier: MIT
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import agent_team  # noqa: E402

EVIDENCE = "docs/evidence/gaie-20-layers/agent-team-concurrency.json"
COMMAND = "python3 scripts/agent_team_concurrency.py record"
CHECK = "python3 -m unittest tests.test_agent_team.ConcurrencyEvidenceTests"
SOURCES = ("governance/policies/agent-team.json", "engineering_os/agent_team.py", "scripts/agent_team_concurrency.py")
CPUS = (1, 2, 4, 8, 16, 64)
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CLAIMS_NOT_MADE = [
    "No agent was started and no model was called to measure concurrency; the host facts are read from the operating system.",
    "20 is the Agent tool's accepted maximum and the policy's session limit, not a measured throughput optimum.",
    "The memory floors are policy floors, not a measured per-agent memory footprint.",
    "No code counts the agents of a live session: the frozen .claude/settings.json has no hook, so live admission is declared.",
    "The load and memory figures are one snapshot of a shared host at recorded_at; admit() is re-run before each launch.",
    "CI does not re-measure the host facts: the check recomputes the derived figures from the recorded facts and cannot tell measured facts from invented ones.",
]


def sources(root=ROOT):
    return {path: hashlib.sha256((pathlib.Path(root) / path).read_bytes()).hexdigest() for path in SOURCES}


def _decision(value):
    return {key: value[key] for key in ("admit", "limit", "reason")}


def evidence(host, recorded_at):
    """The evidence document for recorded host facts {cpus, load1, mem_available_mib} at `recorded_at`."""
    if not isinstance(recorded_at, str) or not _AT.match(recorded_at):
        raise agent_team.AgentTeamError("recorded_at: YYYY-MM-DDTHH:MM:SSZ")
    policy = agent_team.load_policy()
    facts = {key: host[key] for key in sorted(agent_team.HOST_KEYS)}
    agent_team.host_facts(facts)  # validates the recorded facts
    cap = agent_team.class_limits(facts["cpus"], policy=policy)["heavy"]
    admission = {
        "lean_first": _decision(agent_team.admit("lean", 0, facts, policy=policy)),
        "heavy_first": _decision(agent_team.admit("heavy", 0, facts, policy=policy)),
        "lean_at_session_limit": _decision(agent_team.admit("lean", policy["session_limit"], facts, policy=policy)),
        "heavy_at_cap": _decision(agent_team.admit("heavy", {"lean": 0, "heavy": cap}, facts, policy=policy)),
        "lean_during_quota_stop": _decision(agent_team.admit("lean", 0, facts, quota={"state": "stopped"}, policy=policy)),
    }
    rules = policy["concurrency"]
    by_cpus = []
    for cpus in CPUS:
        limits = agent_team.class_limits(cpus, policy=policy)
        spare = cpus - rules["workflow_runner"]["reserved_cpus"]
        by_cpus.append({"cpus": cpus, "lean": limits["lean"], "heavy": limits["heavy"],
                        "heavy_load_ceiling": round(rules["load_gate"]["max_load1_per_cpu"] * cpus, 2),
                        "workflow_runner": min(rules["workflow_runner"]["cap"], spare) if spare >= 1 else None})
    observed = {row["id"]: row for row in rules["observed"]}
    chain, running = [], observed["quota-stop-19"]["values"]["concurrent"]
    for _ in range(5):
        limit = agent_team.class_limits(facts["cpus"], quota={"state": "resumed", "running_at_signal": running},
                                        policy=policy)["total"]
        chain.append({"running_at_signal": running, "resume_limit": limit})
        running = limit
    return {
        "schema": "gaie.agent-team-concurrency/1",
        "title": "Agent-team admission by work class on this host",
        "layer": "L03",
        "kind": "measured host facts, policy arithmetic and orchestrator observations",
        "simulated": False, "model_calls": 0, "agents_started": 0, "network": "none",
        "produced_by": COMMAND, "checked_by": CHECK, "recorded_at": recorded_at,
        "sources": sources(),
        "policy": {"file": agent_team.POLICY_FILE, "version": policy["policy_version"], "sha256": agent_team.digest(policy)},
        "host": dict(facts, how="measured by this command: os.cpu_count(), os.getloadavg()[0] rounded to 2 decimals, "
                                "MemAvailable in /proc/meminfo in MiB"),
        "admission_on_this_host": admission,
        "limits_by_cpus": by_cpus,
        "quota_back_off": chain,
        "rules": agent_team.class_rules(policy),
        "observed": rules["observed"],
        "how": {"host": "measured by this command when it ran",
                "observed": "recorded by the orchestrator during the 2026-11-28 recovery run and kept in the policy",
                "derived": "computed by engineering_os.agent_team from the policy and the recorded host facts"},
        "claims_not_made": CLAIMS_NOT_MADE,
    }


def record(out=None):
    facts = agent_team.host_facts()
    if not facts["how"].endswith(agent_team.MEMORY_HOW["meminfo"]):  # the file's label names /proc/meminfo
        raise agent_team.AgentTeamError(f"record: this host has no readable /proc/meminfo ({facts['how']})")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    document = evidence(facts, now)
    path = pathlib.Path(out) if out else ROOT / EVIDENCE
    path.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return document


def check(path=None):
    document = json.loads((pathlib.Path(path) if path else ROOT / EVIDENCE).read_text(encoding="utf-8"))
    problems = []
    if document.get("sources") != sources():
        problems.append(f"sources changed since the record: run `{COMMAND}`")
    elif document != evidence(document["host"], document["recorded_at"]):
        problems.append("a derived figure differs from a recomputation over the recorded host facts")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent_team_concurrency", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("record", help="measure this host and write the evidence file")
    one.add_argument("--out", help=f"output file (default {EVIDENCE})")
    commands.add_parser("check", help="recompute the evidence from its recorded host facts")
    args = parser.parse_args(argv)
    if args.command == "record":
        document = record(args.out)
        host = document["host"]
        print(f"recorded {document['recorded_at']}: {host['cpus']} CPUs, load1 {host['load1']}, "
              f"MemAvailable {host['mem_available_mib']} MiB; lean first {document['admission_on_this_host']['lean_first']['admit']}, "
              f"heavy first {document['admission_on_this_host']['heavy_first']['admit']}")
        return 0
    problems = check()
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
