"""Tests for the central agent-team policy (governance/policies/agent-team.json) and its loader
engineering_os/agent_team.py: schema, roster equals the registry, numbers equal the cited evidence
(files in the tree and the orchestrator observations the policy records), the admission model by
work class (lean, heavy, load and memory gates, quota back-off, never more than 20), wave plans,
drift guards against the orchestrator and the router, staffing checks that fail closed, the
declared-versus-enforced section and the role-parameterised specialist agent definition.
No test starts an agent or calls a model; host facts are injected unless a test measures them."""
import ast
import contextlib
import copy
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from engineering_os import agent_team, orchestrator
from engineering_os.agent_team import (AgentTeamError, NoStandingTeam, PolicyNotInstalled, admit, check_staffing,
                                       class_limits, classify, concurrency, digest, evidence_status, host_facts,
                                       load_policy, load_registry, plan_waves, reviewer_for, role_card, team_for, validate)
from engineering_os.layers import ROLE_IDS

ROOT = pathlib.Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / "governance/policies/agent-team.json"
POLICY = load_policy()
REGISTRY = load_registry()
NOW = "2026-11-28T06:36:23Z"
SCENARIO_H = json.loads((ROOT / "docs/evidence/gaie-20-layers/scenario-h.json").read_text(encoding="utf-8"))
HOST_LIMITS = json.loads((ROOT / "swarm/evidence/host-limits.json").read_text(encoding="utf-8"))
SPEC = json.loads((ROOT / "tests/fixtures/upgrade/taskapp/gaie-spec.json").read_text(encoding="utf-8"))
SPECIALIST = "agents/gaie-specialist.md"
IDLE = {"cpus": 4, "load1": 0.5, "mem_available_mib": 12000}  # an injected, unloaded 4-CPU host


def idle(cpus=4, **changes):
    return dict(IDLE, cpus=cpus, **changes)


def mutated(**changes):
    policy = copy.deepcopy(POLICY)
    for dotted, value in changes.items():
        *parents, last = dotted.split("__")
        target = policy
        for key in parents:
            target = target[key]
        if value is KeyError:
            del target[last]
        else:
            target[last] = value
    return policy


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = agent_team.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def front_matter(text):
    return dict(line.split(": ", 1) for line in text.split("---\n")[1].strip().splitlines())


class LoadTests(unittest.TestCase):
    def write(self, folder, text):
        path = pathlib.Path(folder) / "agent-team.json"
        path.write_text(text, encoding="utf-8")
        return path

    def test_duplicate_keys_and_bad_json_are_refused(self):
        text = POLICY_PATH.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            duplicate = self.write(folder, text.replace('"session_limit": 20,', '"session_limit": 20, "session_limit": 20,', 1))
            with self.assertRaisesRegex(AgentTeamError, "duplicate JSON key"):
                load_policy(duplicate)
            nested = self.write(folder, text.replace('"start": 4,', '"start": 4, "start": 8,', 1))
            with self.assertRaisesRegex(AgentTeamError, "duplicate JSON key"):
                load_policy(nested)
            gate = self.write(folder, text.replace('"max_load1_per_cpu": 1.5,', '"max_load1_per_cpu": 1.5, "max_load1_per_cpu": 9,', 1))
            with self.assertRaisesRegex(AgentTeamError, "duplicate JSON key"):
                load_policy(gate)
            floor = self.write(folder, text.replace('"heavy": 2048', '"heavy": 2048, "heavy": 1', 1))
            with self.assertRaisesRegex(AgentTeamError, "duplicate JSON key"):
                load_policy(floor)
            for bad in (text.replace('"session_limit": 20', '"session_limit": NaN', 1), text[:-10], ""):
                with self.subTest(bad=bad[-40:]), self.assertRaises(AgentTeamError):
                    load_policy(self.write(folder, bad))
            with self.assertRaises(AgentTeamError) as caught:
                load_policy(pathlib.Path(folder) / "absent.json")
            self.assertNotIsInstance(caught.exception, PolicyNotInstalled)  # a named file that is missing is an error

    def test_schema_and_bounds(self):
        self.assertEqual(list(POLICY)[:3], ["schema_version", "policy_version", "implementation"])
        self.assertEqual(POLICY["schema_version"], 1)
        self.assertRegex(POLICY["policy_version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(POLICY["implementation"], "engineering_os/agent_team.py")
        self.assertTrue((ROOT / POLICY["implementation"]).is_file())
        self.assertEqual(POLICY["registry"], "governance/agent-roles.json")
        self.assertLessEqual(POLICY["session_limit"], agent_team.HARD_SESSION_LIMIT)
        self.assertEqual(agent_team.HARD_SESSION_LIMIT, 20)
        self.assertIs(validate(POLICY, REGISTRY), POLICY)
        self.assertEqual(load_policy(POLICY_PATH), POLICY)
        self.assertEqual(digest(POLICY), team_for("build")["policy_sha256"])


class PolicyTests(unittest.TestCase):
    def test_roles_equal_the_registry(self):
        self.assertEqual(POLICY["roles"], [role["id"] for role in REGISTRY["roles"]])
        self.assertEqual(tuple(POLICY["roles"]), ROLE_IDS)
        self.assertEqual(len(POLICY["roles"]), 20)
        flagged = [role["id"] for role in REGISTRY["roles"] if role["reviewer"]]
        self.assertEqual(flagged, ["independent-assurance-engineer"])
        self.assertEqual(POLICY["mandatory_roles"], flagged)

    def test_build_and_upgrade_staff_all_twenty(self):
        # Owner decision of 2026-11-28: the standing team of a build and of an upgrade is the full roster.
        # Trimming a roster is a later owner decision; change the policy and this assertion together.
        for intent in ("build", "upgrade"):
            team = team_for(intent, 4)
            with self.subTest(intent=intent):
                self.assertEqual(team["roles"], list(ROLE_IDS))
                self.assertEqual((team["size"], team["omitted"]), (20, []))
                self.assertEqual(team["policy_version"], POLICY["policy_version"])
                self.assertEqual(set(team["concurrency"]), {"session_limit", "effective", "start", "workflow_runner",
                                                            "host_cap", "cpus", "agents_per_cpu", "runner", "classes",
                                                            "rule", "basis"})
                self.assertEqual(team["concurrency"]["classes"], {"lean": 20, "heavy": 8})
                self.assertEqual(team["classes"], agent_team.class_rules())
        self.assertEqual(set(POLICY["intents_without_roster"]), {"audit", "accelerate", "repair", "cinematic", "release"})
        for intent in POLICY["intents_without_roster"]:
            with self.subTest(intent=intent), self.assertRaisesRegex(NoStandingTeam, "no standing team"):
                team_for(intent)
        with self.assertRaisesRegex(AgentTeamError, "not in the agent-team policy") as caught:
            team_for("deploy")
        self.assertNotIsInstance(caught.exception, NoStandingTeam)

    def test_a_trimmed_roster_lists_the_rest_as_omitted_with_reasons(self):
        roster = [rid for rid in ROLE_IDS if not rid.startswith(("cinematic", "motion", "gpu"))]
        team = team_for("upgrade", 4, policy=mutated(rosters__upgrade=roster))
        self.assertEqual(team["size"], 17)
        self.assertEqual([row["role"] for row in team["omitted"]],
                         ["cinematic-production-engineer", "motion-sdk-animation-engineer", "gpu-3d-digital-twin-engineer"])
        self.assertTrue(all("not in the upgrade roster" in row["reason"] for row in team["omitted"]))


class NegativeTests(unittest.TestCase):
    def test_policies_that_break_the_bounds_are_refused(self):
        twenty = list(ROLE_IDS)
        cases = {
            "21 roles": mutated(roles=twenty + ["extra-engineer"]),
            "session limit 25": mutated(session_limit=25),
            "session limit 0": mutated(session_limit=0),
            "session limit true": mutated(session_limit=True),
            "roster above a lowered session limit": mutated(session_limit=10),
            "unknown roster role": mutated(rosters__build=twenty[:19] + ["unknown-engineer"]),
            "duplicate roster role": mutated(rosters__build=twenty[:19] + [twenty[0]]),
            "roster out of registry order": mutated(rosters__build=list(reversed(twenty))),
            "roster without the reviewer": mutated(rosters__build=[r for r in twenty if r != "independent-assurance-engineer"]),
            "empty roster": mutated(rosters__build=[]),
            "unknown field": mutated(extra=1),
            "missing field": mutated(declared_vs_enforced=KeyError),
            "schema 2": mutated(schema_version=2),
            "schema true": mutated(schema_version=True),
            "short version": mutated(policy_version="1.0"),
            "other implementation": mutated(implementation="engineering_os/other.py"),
            "start 0": mutated(concurrency__start=0),
            "start above the limit": mutated(concurrency__start=21),
            "agents per CPU 0": mutated(concurrency__agents_per_cpu=0),
            "agents per CPU 1.5": mutated(concurrency__agents_per_cpu=1.5),
            "runner cap 0": mutated(concurrency__workflow_runner__cap=0),
            "intent with roster and reason": mutated(intents_without_roster__build="no"),
            "one testing reviewer": mutated(review__testing_reviewers=["independent-assurance-engineer"]),
            "approvals changed": mutated(review__approvals=["testing"]),
            "bad test name": mutated(declared_vs_enforced__enforced_in_ci=[{"claim": "x", "tests": ["test_agent_team"]}]),
            "no declared-only claims": mutated(declared_vs_enforced__declared_only=[]),
            "consumer reads unknown key": mutated(consumers=[{"file": "engineering_os/orchestrator.py", "reads": ["x"]}]),
        }
        evidence = POLICY["concurrency"]["evidence"]
        cases["evidence with value and contains"] = mutated(concurrency__evidence=[dict(evidence[0], contains="20")] + evidence[1:])
        cases["evidence outside the tree"] = mutated(concurrency__evidence=[dict(evidence[0], file="../x.json")] + evidence[1:])
        cases["no measured session limit"] = mutated(concurrency__evidence=[
            row for row in evidence if not (row["supports"] == "session_limit" and row["kind"] == "measured")])
        cases["nothing supports start"] = mutated(concurrency__evidence=[row for row in evidence if row["supports"] != "start"])
        for name in ("load_gate", "memory_gate", "quota"):
            cases[f"nothing supports {name}"] = mutated(concurrency__evidence=[r for r in evidence if r["supports"] != name])
        observed = [row for row in evidence if row["kind"] == "observed"]
        cases["observed row with a file"] = mutated(concurrency__evidence=evidence + [dict(observed[0], file="x.json")])
        cases["observed row naming no observation"] = mutated(concurrency__evidence=evidence + [dict(observed[0], observation="nope")])
        cases["observed value without a key"] = mutated(concurrency__evidence=evidence + [
            {k: v for k, v in observed[0].items() if k != "key"}])
        rows = POLICY["concurrency"]["observed"]
        cases["observation of another source"] = mutated(concurrency__observed=[dict(rows[0], source="someone")] + rows[1:])
        cases["observation without a UTC time"] = mutated(concurrency__observed=[dict(rows[0], at="08:16")] + rows[1:])
        cases["duplicate observation"] = mutated(concurrency__observed=rows + [rows[0]])
        cases["observation value true"] = mutated(concurrency__observed=[dict(rows[0], values={"cpus": True})] + rows[1:])
        classes = POLICY["concurrency"]["classes"]
        cases["unknown work class"] = mutated(concurrency__classes=dict(classes, medium=classes["lean"]))
        cases["lean limit changed"] = mutated(concurrency__classes=dict(classes, lean=dict(classes["lean"], limit="25")))
        cases["heavy without the load gate"] = mutated(concurrency__classes=dict(classes, heavy=dict(classes["heavy"], gates=["memory"])))
        cases["lean without the memory gate"] = mutated(concurrency__classes=dict(classes, lean=dict(classes["lean"], gates=[])))
        cases["no heavy markers"] = mutated(concurrency__classes=dict(classes, heavy=dict(classes["heavy"], markers=[])))
        cases["no suite runners"] = mutated(concurrency__classes=dict(classes, heavy=dict(classes["heavy"], suite_runners=[])))
        cases["suite runner with a space"] = mutated(concurrency__classes=dict(classes, heavy=dict(classes["heavy"],
                                                                                                suite_runners=["py test"])))
        cases["heavy without suite runners"] = mutated(concurrency__classes=dict(classes, heavy={
            k: v for k, v in classes["heavy"].items() if k != "suite_runners"}))
        cases["lean with suite runners"] = mutated(concurrency__classes=dict(classes, lean=dict(classes["lean"],
                                                                                              suite_runners=["pytest"])))
        cases["load gate 0"] = mutated(concurrency__load_gate__max_load1_per_cpu=0)
        cases["load gate true"] = mutated(concurrency__load_gate__max_load1_per_cpu=True)
        cases["heavy floor below lean"] = mutated(concurrency__memory_gate__min_available_mib={"lean": 4096, "heavy": 1024})
        cases["quota divisor 1"] = mutated(concurrency__quota__resume_divisor=1)
        cases["quota minimum above the limit"] = mutated(concurrency__quota__resume_minimum=21)
        cases["no quota signal"] = mutated(concurrency__quota__signals=[])
        cases["measurement allows test agents"] = mutated(concurrency__measurement="Start agents to measure.")
        cases["missing quota"] = mutated(concurrency__quota=KeyError)
        for name, policy in cases.items():
            with self.subTest(name), self.assertRaises(AgentTeamError):
                validate(policy, REGISTRY)

    def test_a_policy_that_differs_from_the_registry_is_refused(self):
        nineteen = list(ROLE_IDS[:19])
        for name, policy in (("19 roles", mutated(roles=nineteen, rosters__build=nineteen, rosters__upgrade=nineteen)),
                             ("reordered", mutated(roles=[ROLE_IDS[1], ROLE_IDS[0], *ROLE_IDS[2:]]))):
            with self.subTest(name), self.assertRaises(AgentTeamError):
                validate(policy, REGISTRY)
        registry = copy.deepcopy(REGISTRY)
        registry["roles"][0]["reviewer"] = True
        with self.assertRaisesRegex(AgentTeamError, "reviewer role"):
            validate(POLICY, registry)
        with self.assertRaises(AgentTeamError):
            team_for("build", policy=mutated(roles=nineteen, rosters__build=nineteen, rosters__upgrade=nineteen))


class EvidenceTests(unittest.TestCase):
    def test_numbers_equal_the_cited_evidence(self):
        rows = evidence_status(POLICY, ROOT)
        self.assertEqual(len(rows), len(POLICY["concurrency"]["evidence"]))
        self.assertEqual([row for row in rows if row["status"] != "ok"], [])
        cited = {(row["supports"], row.get("file") or row["observation"]) for row in POLICY["concurrency"]["evidence"]}
        for name in agent_team.SUPPORTS:
            self.assertTrue(any(s == name for s, _ in cited), name)
        # the policy numbers are the numbers in those files
        self.assertEqual(POLICY["session_limit"], HOST_LIMITS["agent_tool"]["peak_concurrent_measured"])
        self.assertEqual(POLICY["session_limit"], SCENARIO_H["host_cap_policy"]["session_limit"])
        self.assertEqual(POLICY["concurrency"]["agents_per_cpu"], SCENARIO_H["host_cap_policy"]["agents_per_cpu"])
        self.assertEqual(POLICY["concurrency"]["start"], SCENARIO_H["results"]["next_wave"]["limits"]["start"])
        cap, reserved = map(int, re.search(r"min\((\d+), cores - (\d+)\)", HOST_LIMITS["workflow_tool"]["documented_cap"]).groups())
        self.assertEqual(POLICY["concurrency"]["workflow_runner"], {"cap": cap, "reserved_cpus": reserved})
        cores = HOST_LIMITS["machine"]["cores"]
        self.assertEqual(concurrency(cores)["workflow_runner"], HOST_LIMITS["workflow_tool"]["peak_concurrent_measured"])
        self.assertEqual(concurrency(SCENARIO_H["host_cap_policy"]["cpus"])["effective"], SCENARIO_H["host_cap_policy"]["cap"])
        stages = json.loads((ROOT / "swarm/phase2/evidence/stages.json").read_text(encoding="utf-8"))["stages"]
        self.assertEqual(max(stage.get("peak_concurrent_agents") or 0 for stage in stages), POLICY["session_limit"])

    def test_a_changed_number_is_reported_as_a_mismatch(self):
        evidence = copy.deepcopy(POLICY["concurrency"]["evidence"])
        evidence[0]["value"] = 21
        evidence[1]["contains"] = "at most 21 agents"
        evidence[2]["pointer"] = ["totals", "no-such-key"]
        observed = next(i for i, row in enumerate(evidence) if row["kind"] == "observed" and "value" in row)
        evidence[observed]["value"] = evidence[observed]["value"] + 1
        rows = evidence_status(mutated(concurrency__evidence=evidence), ROOT)
        self.assertEqual([row["status"] for row in rows[:3]], ["mismatch"] * 3)
        self.assertEqual(rows[observed]["status"], "mismatch")
        with tempfile.TemporaryDirectory() as folder:  # a vendored copy has no swarm/ or docs/; observations travel with the policy
            rows = evidence_status(POLICY, folder)
            self.assertEqual({row["status"] for row in rows if "file" in row}, {"absent"})
            self.assertEqual({row["status"] for row in rows if "observation" in row}, {"ok"})

    def test_observations_are_the_orchestrator_facts_of_this_run(self):
        rows = {row["id"]: row for row in POLICY["concurrency"]["observed"]}
        self.assertEqual(set(rows), {"agent-tool-20", "quota-stop-19", "batch-18", "load-0837", "load-1150"})
        self.assertEqual({row["source"] for row in rows.values()}, {"orchestrator-observed-2026-11-28"})
        self.assertEqual(rows["agent-tool-20"]["values"], {"cpus": 4, "agent_tool_concurrent": 20, "workflow_runner_concurrent": 2})
        self.assertEqual(rows["quota-stop-19"]["at"], "2026-11-28T08:16Z/2026-11-28T08:36Z")
        self.assertIn("HTTP 429", rows["quota-stop-19"]["fact"])
        self.assertEqual(rows["batch-18"]["values"]["fork_or_memory_failures"], 0)
        self.assertEqual((rows["load-0837"]["values"]["load1"], rows["load-1150"]["values"]["load1"]), (1.76, 1.79))
        # the gates sit where the observations put them: the observed healthy loads pass, the lowest failing load does not
        ceiling = POLICY["concurrency"]["load_gate"]["max_load1_per_cpu"] * 4
        self.assertLess(max(rows["load-0837"]["values"]["load1"], rows["load-1150"]["values"]["load1"]), ceiling)
        self.assertLess(ceiling, 8.5)
        self.assertIn("load avg ~8.5 on 4 shared CPUs", SCENARIO_H["host_pressure"][2]["note"])
        self.assertEqual(rows["agent-tool-20"]["values"]["agent_tool_concurrent"], POLICY["session_limit"])
        self.assertEqual(concurrency(4)["workflow_runner"], rows["agent-tool-20"]["values"]["workflow_runner_concurrent"])


class ConcurrencyTests(unittest.TestCase):
    def test_effective_start_and_runner(self):
        four = concurrency(4)
        self.assertEqual((four["session_limit"], four["effective"], four["start"], four["workflow_runner"]), (20, 8, 4, 2))
        self.assertEqual((concurrency(4, runner="workflow")["effective"], concurrency(4, runner="workflow")["start"]), (2, 2))
        self.assertEqual((concurrency(64)["effective"], concurrency(64)["start"], concurrency(64)["workflow_runner"]), (20, 4, 16))
        self.assertEqual((concurrency(1)["effective"], concurrency(1)["start"], concurrency(1)["workflow_runner"]), (2, 2, None))
        for cpus in (1, 2, 3, 4, 8, 10, 64, 4096):
            with self.subTest(cpus=cpus):
                self.assertEqual(concurrency(cpus)["effective"], orchestrator.host_cap(cpus)["cap"])
                self.assertLessEqual(concurrency(cpus)["effective"], 20)
        with self.assertRaisesRegex(AgentTeamError, "workflow runner"):
            concurrency(2, runner="workflow")
        for bad in (0, -1, True, 1.5, "4"):
            with self.subTest(cpus=bad), self.assertRaises(AgentTeamError):
                concurrency(bad)
        with self.assertRaises(AgentTeamError):
            concurrency(4, runner="threads")

    def test_a_policy_edit_changes_the_cap(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "agent-team.json"
            path.write_text(json.dumps(mutated(concurrency__agents_per_cpu=1)), encoding="utf-8")
            edited = load_policy(path)
        self.assertEqual(concurrency(4, policy=edited)["effective"], 4)
        self.assertEqual(orchestrator.host_cap(4, edited["concurrency"]["agents_per_cpu"])["cap"], 4)


class AdmissionTests(unittest.TestCase):
    """admit(): lean up to the session limit, heavy up to agents_per_cpu x CPUs below the load gate, memory floors,
    quota stop and resume at half, never more than 20, fail closed."""

    def test_limits_per_class_on_4_8_16_64_cpus(self):
        for cpus, heavy in ((4, 8), (8, 16), (16, 20), (64, 20)):
            host = idle(cpus)
            with self.subTest(cpus=cpus):
                self.assertEqual(class_limits(cpus), dict(class_limits(cpus), lean=20, heavy=heavy, total=20))
                lean = admit("lean", 19, host)
                self.assertEqual((lean["admit"], lean["limit"]), (True, 20))
                self.assertFalse(admit("lean", 20, host)["admit"])
                self.assertIn("session: 20 agents running, limit 20", admit("lean", 20, host)["reason"])
                self.assertEqual((admit("heavy", heavy - 1, host)["admit"], admit("heavy", heavy - 1, host)["limit"]), (True, heavy))
                refused = admit("heavy", heavy, host)
                self.assertFalse(refused["admit"])
                self.assertIn("heavy cap" if heavy < 20 else "session", refused["reason"])
                # lean work does not count against the heavy cap, but every class counts against the session
                mixed = {"lean": 20 - heavy, "heavy": heavy - 1}
                self.assertEqual(admit("heavy", mixed, host)["admit"], heavy - 1 + 20 - heavy < 20)
                self.assertTrue(admit("heavy", {"lean": 3, "heavy": 0}, host)["admit"])
        self.assertEqual(class_limits(4, runner="workflow")["total"], 2)
        self.assertFalse(admit("lean", 2, idle(4), runner="workflow")["admit"])
        self.assertEqual(admit("heavy", 0, idle(1))["limit"], 2)

    def test_load_gate_holds_heavy_work_only(self):
        for load, open_ in ((5.99, True), (6.0, False), (29.0, False)):
            with self.subTest(load=load):
                heavy = admit("heavy", 0, idle(4, load1=load))
                self.assertEqual(heavy["admit"], open_)
                self.assertEqual(heavy["gates"]["load"], {"ceiling": 6.0, "load1": load, "open": open_})
                if not open_:
                    self.assertIn("load gate: 1-minute load", heavy["reason"])
                self.assertTrue(admit("lean", 0, idle(4, load1=load))["admit"])
                self.assertNotIn("load", admit("lean", 0, idle(4, load1=load))["gates"])
        self.assertTrue(admit("heavy", 0, idle(64, load1=95.0))["admit"])  # 1.5 x 64 = 96
        unmeasured = admit("heavy", 0, idle(4, load1=None))
        self.assertEqual((unmeasured["admit"], unmeasured["reason"]), (False, "load gate: the 1-minute load average is not measurable"))

    def test_memory_gate_has_a_floor_per_class(self):
        self.assertTrue(admit("lean", 0, idle(mem_available_mib=1024))["admit"])
        self.assertFalse(admit("lean", 0, idle(mem_available_mib=1023))["admit"])
        self.assertTrue(admit("heavy", 0, idle(mem_available_mib=2048))["admit"])
        tight = admit("heavy", 0, idle(mem_available_mib=1500))
        self.assertEqual(tight["admit"], False)
        self.assertIn("memory gate: MemAvailable 1500 MiB is below the heavy floor 2048 MiB", tight["reason"])
        self.assertTrue(admit("lean", 0, idle(mem_available_mib=1500))["admit"])
        for work in ("lean", "heavy"):
            unmeasured = admit(work, 0, idle(mem_available_mib=None))
            self.assertEqual((unmeasured["admit"], unmeasured["reason"]), (False, agent_team.MEMORY_UNKNOWN))
            self.assertIn("memory unknown", unmeasured["reason"])

    def test_quota_signal_stops_launching_and_resumes_at_half(self):
        stopped = {"state": "stopped"}
        for work in ("lean", "heavy"):
            decision = admit(work, 0, IDLE, quota=stopped)
            self.assertEqual((decision["admit"], decision["limit"]), (False, 0))
            self.assertIn("stop launching and let running agents finish", decision["reason"])
        # the 08:36Z stop: 19 agents ran; after the reset the session resumes at 9, then 4, 2, 1, never 0
        chain, running = [], 19
        for _ in range(5):
            limit = admit("lean", 0, IDLE, quota={"state": "resumed", "running_at_signal": running})["limit"]
            chain.append(limit)
            running = limit
        self.assertEqual(chain, [9, 4, 2, 1, 1])
        resumed = {"state": "resumed", "running_at_signal": 19}
        self.assertTrue(admit("lean", 8, IDLE, quota=resumed)["admit"])
        self.assertFalse(admit("lean", 9, IDLE, quota=resumed)["admit"])
        self.assertIn("resumed at half: 9", admit("lean", 9, IDLE, quota=resumed)["reason"])
        self.assertEqual(admit("heavy", 0, IDLE, quota={"state": "resumed", "running_at_signal": 6})["limit"], 3)
        self.assertEqual(admit("heavy", 0, IDLE, quota=resumed)["limit"], 8)  # half of 19 is above the heavy cap
        self.assertEqual(admit("lean", 0, IDLE, quota={"state": "resumed", "running_at_signal": 0})["limit"], 1)
        self.assertEqual(admit("lean", 0, IDLE, quota={"state": "resumed", "running_at_signal": 20})["limit"], 10)
        # review-concurrency-20 CC20-3: no session ran more than session_limit agents, so a larger count is refused
        # instead of turning "resume at half" into the full session limit
        for count in (21, 40, 4096, 4097):
            with self.subTest(running_at_signal=count), self.assertRaisesRegex(AgentTeamError, "from 0 to 20"):
                admit("lean", 19, IDLE, quota={"state": "resumed", "running_at_signal": count})
        lowered = mutated(session_limit=10, rosters__build=list(ROLE_IDS[:9]) + ["independent-assurance-engineer"],
                          rosters__upgrade=list(ROLE_IDS[:9]) + ["independent-assurance-engineer"],
                          concurrency__workflow_runner__cap=10)
        self.assertEqual(class_limits(4, quota={"state": "resumed", "running_at_signal": 10}, policy=lowered)["total"], 5)
        with self.assertRaisesRegex(AgentTeamError, "from 0 to 10"):
            class_limits(4, quota={"state": "resumed", "running_at_signal": 11}, policy=lowered)

    def test_never_more_than_twenty_or_the_tools_own_limit(self):
        greedy = mutated(concurrency__agents_per_cpu=64)
        for cpus in (1, 2, 3, 4, 5, 8, 10, 16, 64, 4096):
            for runner in ("agent", "workflow"):
                if runner == "workflow" and cpus < 3:
                    continue
                with self.subTest(cpus=cpus, runner=runner):
                    tool = 20 if runner == "agent" else min(16, cpus - 2)
                    for policy in (None, greedy):
                        limits = class_limits(cpus, runner=runner, policy=policy)
                        self.assertLessEqual(max(limits["lean"], limits["heavy"], limits["total"]), min(20, tool))
                    for running in range(0, 22):
                        for work in ("lean", "heavy"):
                            decision = admit(work, running, idle(cpus, load1=0.0), runner=runner)
                            self.assertLessEqual(decision["limit"], 20)
                            if decision["admit"]:
                                self.assertLess(running, min(20, tool))
        self.assertEqual(admit("lean", 0, idle(4096, load1=0.0), policy=greedy)["limit"], 20)

    def test_unknown_classes_and_bad_input_fail_closed(self):
        cases = {
            "unknown class": (("medium", 0, IDLE), {}),
            "no class": ((None, 0, IDLE), {}),
            "negative running": (("lean", -1, IDLE), {}),
            "running true": (("lean", True, IDLE), {}),
            "running 1.5": (("lean", 1.5, IDLE), {}),
            "running as text": (("lean", "3", IDLE), {}),
            "running with an unknown class": (("lean", {"lean": 1, "heavy": 0, "medium": 1}, IDLE), {}),
            "host without memory": (("lean", 0, {"cpus": 4, "load1": 0.1}), {}),
            "host with an unknown fact": (("lean", 0, dict(IDLE, gpu=1)), {}),
            "host with 0 CPUs": (("lean", 0, idle(0)), {}),
            "host with a negative load": (("heavy", 0, idle(load1=-1.0)), {}),
            "host with memory as text": (("heavy", 0, idle(mem_available_mib="lots")), {}),
            "quota of another state": (("lean", 0, IDLE), {"quota": {"state": "paused"}}),
            "quota resumed without a count": (("lean", 0, IDLE), {"quota": {"state": "resumed"}}),
            "quota stopped with a count": (("lean", 0, IDLE), {"quota": {"state": "stopped", "running_at_signal": 3}}),
            "unknown runner": (("lean", 0, IDLE), {"runner": "threads"}),
            "workflow runner on 2 CPUs": (("lean", 0, idle(2)), {"runner": "workflow"}),
        }
        for name, (args, options) in cases.items():
            with self.subTest(name), self.assertRaises(AgentTeamError):
                admit(*args, **options)

    def test_host_facts_are_measured_here_when_not_injected(self):
        facts = host_facts()
        self.assertEqual((facts["source"], facts["cpus"]), ("measured", os.cpu_count() or 1))
        self.assertTrue(facts["load1"] is None or isinstance(facts["load1"], float))
        self.assertTrue(facts["mem_available_mib"] is None or isinstance(facts["mem_available_mib"], int))
        if pathlib.Path("/proc/meminfo").is_file():
            self.assertGreater(facts["mem_available_mib"], 0)
        self.assertEqual(host_facts(IDLE), dict(IDLE, source="injected"))
        with tempfile.TemporaryDirectory() as folder:
            sample = pathlib.Path(folder) / "meminfo"
            sample.write_text("MemTotal: 16473316 kB\nMemAvailable: 15259716 kB\n", encoding="ascii")
            self.assertEqual(agent_team._meminfo(sample), 15259716 // 1024)
            sample.write_text("MemTotal: 16473316 kB\n", encoding="ascii")
            self.assertIsNone(agent_team._meminfo(sample))
            self.assertIsNone(agent_team._meminfo(pathlib.Path(folder) / "absent"))

    def test_memory_falls_back_to_sysconf_and_else_refuses_as_unknown(self):
        """review-concurrency-20 CC20-4: without /proc/meminfo (macOS, Windows) admit used to refuse every class."""
        pages = {"SC_AVPHYS_PAGES": 524288, "SC_PAGE_SIZE": 4096}  # 2048 MiB free
        with mock.patch.object(agent_team, "_meminfo", return_value=None), \
                mock.patch.object(agent_team.os, "sysconf", side_effect=lambda name: pages[name]):
            facts = host_facts()
            self.assertEqual(facts["mem_available_mib"], 2048)
            self.assertTrue(facts["how"].endswith(agent_team.MEMORY_HOW["sysconf"]))
            self.assertIn("lower bound", facts["how"])
            self.assertIn(run_cli("admit", "--class", "lean", "--running", "0", "--json")[0], (0, 1))
            self.assertTrue(admit("lean", 0)["gates"]["memory"]["open"])
        for missing in (ValueError("SC_AVPHYS_PAGES"), AttributeError("sysconf"), OSError(22, "EINVAL")):
            with self.subTest(sysconf=type(missing).__name__), mock.patch.object(agent_team, "_meminfo", return_value=None), \
                    mock.patch.object(agent_team.os, "sysconf", side_effect=missing):
                facts = host_facts()
                self.assertIsNone(facts["mem_available_mib"])
                self.assertTrue(facts["how"].endswith(agent_team.MEMORY_HOW[None]))
                for work in ("lean", "heavy"):
                    decision = admit(work, 0)
                    self.assertFalse(decision["admit"])
                    if work == "lean":  # heavy may first meet the live load gate; lean meets only the memory gate
                        self.assertEqual(decision["reason"], agent_team.MEMORY_UNKNOWN)
                code, out, _ = run_cli("admit", "--class", "lean", "--running", "0")
                self.assertEqual(code, 1)
                self.assertIn("memory unknown", out)
        with mock.patch.object(agent_team.os, "sysconf", side_effect=lambda name: {"SC_AVPHYS_PAGES": -1, "SC_PAGE_SIZE": 4096}[name]):
            self.assertIsNone(agent_team._sysconf_mib())
        # the evidence command records MemAvailable from /proc/meminfo only, so its label stays true
        with mock.patch.object(agent_team, "_meminfo", return_value=None), \
                mock.patch.object(agent_team.os, "sysconf", side_effect=lambda name: pages[name]), \
                tempfile.TemporaryDirectory(prefix="gaie-atm-") as folder:
            with self.assertRaisesRegex(AgentTeamError, "no readable /proc/meminfo"):
                concurrency_generator().record(pathlib.Path(folder) / "evidence.json")
            self.assertEqual(list(pathlib.Path(folder).iterdir()), [])

    def test_cli_admit(self):
        run = lambda *argv: run_cli("admit", *argv)
        code, out, _ = run("--class", "lean", "--running", "3", "--json")
        decision = json.loads(out)
        self.assertEqual((code, decision["work_class"], decision["limit"]), (0 if decision["admit"] else 1, "lean", 20))
        self.assertEqual(decision["host"]["source"], "measured")
        code, out, _ = run("--class", "heavy", "--running", "20")
        self.assertEqual(code, 1)
        self.assertIn("admit heavy: no", out)
        code, out, err = run("--class", "medium", "--json")
        self.assertEqual((code, json.loads(out)["admit"]), (2, False))
        self.assertIn("work class 'medium'", err)
        self.assertEqual(run("--class", "lean", "--quota-stopped")[0], 1)
        code, out, _ = run("--class", "lean", "--resume-from", "19", "--running", "9", "--json")
        self.assertEqual((code, json.loads(out)["limit"]), (1, 9))
        self.assertEqual(run("--class", "heavy", "--running", "2", "--running-heavy", "3")[0], 2)
        self.assertEqual(run("--class", "lean", "--running", "-1")[0], 2)
        for count in ("21", "40", "4096"):  # CC20-3: --resume-from above the session limit is bad input (exit 2)
            with self.subTest(resume_from=count):
                code, out, err = run("--class", "lean", "--running", "19", "--resume-from", count, "--json")
                self.assertEqual((code, json.loads(out)["admit"]), (2, False))
                self.assertIn("quota.running_at_signal: an integer from 0 to 20", err)
        code, out, _ = run("--class", "lean", "--running", "19", "--resume-from", "20", "--json")
        self.assertEqual((code, json.loads(out)["limit"]), (1, 10))


class WaveTests(unittest.TestCase):
    """plan_waves(): every task gets a work class; waves respect admit() and the dependencies."""

    def tasks(self, heavy, lean):
        return ([{"id": f"h{n}", "acceptance": "python3 -m unittest discover -s tests"} for n in range(heavy)]
                + [{"id": f"l{n}", "acceptance": "python3 -m unittest tests.test_agent_team"} for n in range(lean)])

    def test_work_classes_come_from_the_acceptance(self):
        heavy = ["python3 -m unittest discover -s tests", "run the full suite", "npx playwright test",
                 "headless Chromium screenshot", "render the film at 1080p", "ffmpeg -i in.mov out.mp4", "npm run build"]
        # review-concurrency-20 CC20-2: common full-suite and browser-build commands (bare runners discover a suite)
        heavy += ["python3 -m unittest", "python3 -m unittest -v", "python3 -m pytest", "pytest -q", "pytest tests/",
                  "make test", "tox", "cargo test", "go test ./...", "npm run test", "yarn test", "pnpm test",
                  "npx vite build", "next build", "puppeteer screenshot", "python3 -m unittest -k router",
                  "python3 -m unittest tests.test_agent_team && python3 -m unittest", "/usr/bin/python3 -m pytest -x",
                  "pytest -c setup.cfg"]
        for text in heavy:
            with self.subTest(text=text):
                self.assertEqual(classify({"id": "t", "acceptance": text})[0], "heavy")
        self.assertEqual(classify({"id": "t", "acceptance": "python3 -m pytest"})[1],
                         "its acceptance runs 'pytest' with no test id (a whole suite)")
        for text in ("python3 -m unittest tests.test_agent_team", "read the router and review the diff", "edit AGENT_TEAM.md",
                     "python3 -m unittest -v tests.test_agent_team.WaveTests", "python3 -m unittest tests/test_agent_team.py",
                     "pytest tests/test_agent_team.py::WaveTests::test_dependencies_order_the_waves",
                     "python3 -m pytest -q tests/test_gaie_router.py", "use unittest.mock to patch the loader",
                     ["python3 -m unittest tests.test_agent_team", "python3 -m unittest tests.test_gaie_router"]):
            with self.subTest(text=text):
                self.assertEqual(classify({"id": "t", "acceptance": text}), ("lean", "no full suite, browser build or render in its acceptance"))
        pytest_wave = plan_waves([{"id": f"t{n}", "acceptance": "python3 -m pytest"} for n in range(20)], IDLE)
        self.assertEqual([(w["heavy"], w["lean"]) for w in pytest_wave["waves"]], [(8, 0), (8, 0), (4, 0)])
        self.assertEqual(classify({"id": "t", "work_class": "lean", "commands": ["python3 -m unittest discover"]}),
                         ("heavy", "declared lean, but its acceptance runs 'unittest discover'"))
        self.assertEqual(classify({"id": "t", "work_class": "heavy"}), ("heavy", "declared heavy"))
        # fail closed: a task that says nothing about its work is heavy; only a declared lean class keeps it lean
        for bare in ({"id": "t"}, {"id": "t", "acceptance": ""}, {"id": "t", "acceptance": [], "commands": [" "]}):
            with self.subTest(bare=bare):
                self.assertEqual(classify(bare), ("heavy", agent_team.UNKNOWN_WORK))
        self.assertEqual(classify({"id": "t", "work_class": "lean"}), ("lean", "declared lean"))
        for bad in ({"id": "t", "work_class": "medium"}, {"id": "t", "acceptance": 3}, {"id": "t", "commands": [1]}, []):
            with self.subTest(bad=bad), self.assertRaises(AgentTeamError):
                classify(bad)

    def test_runner_options_are_not_positional_test_targets(self):
        for command in ("python3 -m unittest -k tests.test_agent_team",
                        "pytest --junitxml tests/report.py", "pytest --junit-xml=tests/report.py",
                        "pytest --unknown tests/test_agent_team.py",
                        "pytest -k -- tests/test_agent_team.py"):
            with self.subTest(command=command):
                self.assertEqual(classify({"commands": [command], "work_class": "lean"})[0], "heavy")
        for command in ("python3 -m unittest -k tests.test_agent_team tests.test_gaie_router",
                        "pytest --junitxml=tests/report.py tests/test_agent_team.py",
                        "pytest -q -k 'admit and not quota' -- tests/test_agent_team.py"):
            with self.subTest(command=command):
                self.assertEqual(classify({"commands": [command]})[0], "lean")

    def test_waves_respect_admission_on_four_cpus(self):
        plan = plan_waves(self.tasks(12, 10), IDLE)
        self.assertEqual([(w["heavy"], w["lean"]) for w in plan["waves"]], [(8, 10), (4, 0)])
        self.assertEqual(plan["waves"][0]["tasks"][:8], [f"h{n}" for n in range(8)])
        self.assertEqual((plan["blocked"], plan["limits"]), ([], {"lean": 20, "heavy": 8, "total": 20}))
        self.assertEqual(plan["classes"]["h0"]["class"], "heavy")
        lean = plan_waves(self.tasks(0, 25), IDLE)
        self.assertEqual([len(w["tasks"]) for w in lean["waves"]], [20, 5])
        for wave in plan["waves"] + lean["waves"]:
            self.assertLessEqual(len(wave["tasks"]), 20)
            self.assertLessEqual(wave["heavy"], 8)
        on64 = plan_waves(self.tasks(30, 0), idle(64))
        self.assertEqual([w["heavy"] for w in on64["waves"]], [20, 10])

    def test_gates_and_quota_block_waves_with_a_reason(self):
        loaded = plan_waves(self.tasks(3, 4), idle(load1=7.0))
        self.assertEqual([w["tasks"] for w in loaded["waves"]], [["l0", "l1", "l2", "l3"]])
        self.assertEqual([row["id"] for row in loaded["blocked"]], ["h0", "h1", "h2"])
        self.assertTrue(all(row["reason"].startswith("load gate") for row in loaded["blocked"]))
        stopped = plan_waves(self.tasks(1, 2), IDLE, quota={"state": "stopped"})
        self.assertEqual((stopped["waves"], len(stopped["blocked"])), ([], 3))
        self.assertTrue(all(row["reason"].startswith("quota") for row in stopped["blocked"]))
        resumed = plan_waves(self.tasks(0, 12), IDLE, quota={"state": "resumed", "running_at_signal": 19})
        self.assertEqual([len(w["tasks"]) for w in resumed["waves"]], [9, 3])

    def test_dependencies_order_the_waves(self):
        tasks = [{"id": "a", "work_class": "lean"}, {"id": "b", "depends_on": ["a"], "work_class": "lean"},
                 {"id": "c", "depends_on": ["a"], "work_class": "lean"},
                 {"id": "d", "depends_on": ["b", "c"], "acceptance": "unittest discover"}]
        self.assertEqual([w["tasks"] for w in plan_waves(tasks, IDLE)["waves"]], [["a"], ["b", "c"], ["d"]])
        blocked = plan_waves(tasks, idle(load1=9.0))
        self.assertEqual([row["id"] for row in blocked["blocked"]], ["d"])
        # The orchestrator's development lanes run full suites and carry no acceptance text, so they are heavy:
        # the 13-lane dependency wave B-F splits at the heavy cap (8 on 4 CPUs), as the policy's waves.size says.
        twenty = orchestrator.plan("gaie-20-layer", now=NOW)
        numbers = sorted({t["wave"] for t in twenty["tasks"]})
        self.assertEqual([sum(1 for t in twenty["tasks"] if t["wave"] == n) for n in numbers], [3, 13, 2, 2])
        waves = plan_waves(twenty["tasks"], IDLE)
        self.assertEqual([len(w["tasks"]) for w in waves["waves"]], [3, 8, 5, 2, 2])
        self.assertEqual([w["heavy"] for w in waves["waves"]], [3, 8, 5, 2, 2])
        self.assertEqual({row["class"] for row in waves["classes"].values()}, {"heavy"})
        self.assertEqual({row["reason"] for row in waves["classes"].values()}, {agent_team.UNKNOWN_WORK})
        cap = concurrency(4)["effective"]
        self.assertEqual(cap, orchestrator.host_cap(4)["cap"])
        self.assertLessEqual(max(len(w["tasks"]) for w in waves["waves"]), cap)
        self.assertIn("13 ready full-suite development lanes run 8+5 at the heavy cap", POLICY["waves"]["size"])
        for name, bad in (("cycle", [{"id": "a", "depends_on": ["b"]}, {"id": "b", "depends_on": ["a"]}]),
                          ("unknown dependency", [{"id": "a", "depends_on": ["z"]}]),
                          ("self dependency", [{"id": "a", "depends_on": ["a"]}]),
                          ("duplicate id", [{"id": "a"}, {"id": "a"}]),
                          ("no id", [{"acceptance": "x"}]),
                          ("empty", []),
                          ("too many", [{"id": f"t{n}"} for n in range(agent_team.MAX_TASKS + 1)]),
                          ("not a list", {"id": "a"})):
            with self.subTest(name), self.assertRaises(AgentTeamError):
                plan_waves(bad, IDLE)


BUILD_COMMANDS = ("build a new system", "ابنِ نظامًا جديدًا", "create a new platform", "أنشئ منصة جديدة",
                  "build a new SaaS platform for clinics", "ابنِ نظامًا جديدًا لإدارة المشاريع")
UPGRADE_COMMANDS = ("upgrade Sadeed", "طور سديد", "develop Sadeed comprehensively", "improve the security of Sadeed",
                    "طور واجهة سديد", "upgrade all my projects", "طور جميع مشاريعي")
HOST_WORDS = ("effective", "load1", "mem_available_mib", "host_cap", "cpu_count")


def build_spec():
    try:
        from tests.test_build_engine import scenario_a_spec
    except ImportError:  # imported from the tests directory (discover -s tests, layers.verify)
        from test_build_engine import scenario_a_spec
    return scenario_a_spec()


class TeamRecordTests(unittest.TestCase):
    """Every build and upgrade route plan and every engine plan result carries a valid team record."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="gaie-at-", dir="/tmp" if os.path.isdir("/tmp") else None)
        cls.base = pathlib.Path(cls.tmp.name)
        (cls.base / "home").mkdir(mode=0o700)
        cls.env = {"GAIE_HOME": str(cls.base / "home")}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def assertValidRecord(self, record, intent, status):
        self.assertIs(agent_team.check_team_record(record), record)
        self.assertEqual((record["intent"], record["status"]), (intent, status))
        self.assertEqual((record["policy_version"], record["policy_sha256"]), (POLICY["policy_version"], digest(POLICY)))
        self.assertEqual(record["concurrency"], agent_team.class_rules())
        self.assertEqual(len(record["roles"]) + len(record["omitted"]), 20)
        self.assertLessEqual(len(record["roles"]), 20)
        self.assertTrue(all(row["reason"].strip() for row in record["omitted"]))
        for word in HOST_WORDS:  # deterministic: a plan holds policy numbers, never a host fact
            self.assertNotIn(f'"{word}"', json.dumps(record))

    def test_team_record_per_intent(self):
        for intent in POLICY["rosters"]:
            with self.subTest(intent=intent):
                record = agent_team.team_record(intent)
                self.assertValidRecord(record, intent, "staffed")
                self.assertEqual(record["roles"], POLICY["rosters"][intent])
                self.assertEqual(record["reviewers"], {rid: reviewer_for(rid) for rid in record["roles"]})
                self.assertEqual(record["spawn"]["agent_type"], "gaie-specialist")
                self.assertEqual(record["spawn"]["admit"], "python3 -m engineering_os.agent_team admit --class lean|heavy --running N")
                self.assertEqual(record, agent_team.team_record(intent))
        for intent, reason in POLICY["intents_without_roster"].items():
            with self.subTest(intent=intent):
                record = agent_team.team_record(intent)
                self.assertValidRecord(record, intent, "no-roster")
                self.assertEqual((record["roles"], record["reviewers"]), ([], {}))
                self.assertTrue(all(reason in row["reason"] for row in record["omitted"]))
        with self.assertRaisesRegex(AgentTeamError, "not in the agent-team policy"):
            agent_team.team_record("deploy")

    def test_records_that_break_the_rules_are_refused(self):
        good = agent_team.team_record("build")
        twenty = list(ROLE_IDS)
        def changed(**fields):
            return dict(copy.deepcopy(good), **fields)
        cases = {
            "21 agents": changed(roles=twenty + ["extra-engineer"]),
            "unknown role": changed(roles=twenty[:19] + ["nobody"]),
            "repeated role": changed(roles=twenty[:19] + [twenty[0]]),
            "a role neither staffed nor omitted": changed(roles=twenty[:19],
                                                          reviewers={r: v for r, v in good["reviewers"].items() if r in twenty[:19]}),
            "omitted without a reason": changed(roles=twenty[:19], omitted=[{"role": twenty[19], "reason": " "}],
                                                reviewers={r: v for r, v in good["reviewers"].items() if r in twenty[:19]}),
            "self review": changed(reviewers=dict(good["reviewers"], **{twenty[6]: twenty[6]})),
            "missing reviewer": changed(reviewers={r: v for r, v in good["reviewers"].items() if r != twenty[0]}),
            "old policy version": changed(policy_version="1.0.0"),
            "other digest": changed(policy_sha256="0" * 64),
            "edited concurrency": changed(concurrency=dict(good["concurrency"], session_limit=25)),
            "host fact in the plan": changed(concurrency=dict(good["concurrency"], effective=8)),
            "unknown field": changed(extra=1),
            "unknown intent": changed(intent="deploy"),
            "no-roster intent with roles": changed(intent="audit", status="no-roster"),
            "staffed record without the reviewer role": changed(mandatory=[]),
            "other agent type": changed(spawn=dict(good["spawn"], agent_type="general-purpose")),
            "session limit 21": changed(session_limit=21),
            "not a record": [],
        }
        # review-concurrency-20 CC20-6: a non-string omitted role is refused (it raised TypeError), and every reviewer
        # is the one the policy's review rule names, not merely some other role
        nineteen = {r: v for r, v in good["reviewers"].items() if r in twenty[:19]}
        for name, role in (("omitted role 7", 7), ("omitted role list", ["x"]), ("omitted role None", None),
                           ("omitted role upper case", "GPU")):
            cases[name] = changed(roles=twenty[:19], omitted=[{"role": role, "reason": "x"}], reviewers=nineteen)
        architect = "chief-engineering-architect"
        cases["every reviewer is the chief architect"] = changed(reviewers={
            rid: architect if rid != architect else "independent-assurance-engineer" for rid in good["roles"]})
        cases["one reviewer off the rule"] = changed(reviewers=dict(good["reviewers"], **{twenty[6]: "testing-self-healing-engineer"}))
        cases["reviewer not a string"] = changed(reviewers=dict(good["reviewers"], **{twenty[6]: ["independent-assurance-engineer"]}))
        for name, record in cases.items():
            with self.subTest(name), self.assertRaises(AgentTeamError):
                agent_team.check_team_record(record)
        trimmed = mutated(rosters__build=[r for r in twenty if r != "gpu-3d-digital-twin-engineer"])
        with self.assertRaisesRegex(AgentTeamError, "not in the build roster"):
            agent_team.check_team_record(good, policy=trimmed)
        self.assertEqual(len(agent_team.team_record("build", policy=trimmed)["roles"]), 19)

    def test_every_build_and_upgrade_route_plan_carries_the_team(self):
        from engineering_os import gaie_router
        expected = {name: agent_team.class_rules()[name] for name in ("lean", "heavy", "quota")}
        for intent, commands in (("build", BUILD_COMMANDS), ("upgrade", UPGRADE_COMMANDS)):
            for command in commands:
                with self.subTest(command=command):
                    plan = gaie_router.route(command, environ=self.env)
                    self.assertEqual((plan["status"], plan["intent"]), ("routed", intent))
                    agents = plan["agents"]
                    self.assertEqual(agents["team"], POLICY["rosters"][intent])
                    self.assertEqual(agents["team_policy"]["version"], POLICY["policy_version"])
                    self.assertEqual(agents["concurrency"]["classes"], expected)
                    self.assertEqual(agents["concurrency"]["admit"],
                                     "python3 -m engineering_os.agent_team admit --class lean|heavy --running N")
                    self.assertLessEqual(len(agents["team"]), agents["maximum"])
                    self.assertEqual(check_staffing({"intent": intent, "roles": agents["team"]})["counts"]["staffed"], 20)
                    # CC20-7: the route's team block names each staffed role's reviewer by the policy's review rule
                    self.assertEqual(agents["reviewers"], agent_team.team_record(intent)["reviewers"])
                    self.assertEqual(set(agents["reviewers"]), set(agents["team"]))
                    self.assertTrue(all(agents["reviewers"][rid] == reviewer_for(rid) != rid for rid in agents["team"]))
                    for word in HOST_WORDS:
                        self.assertNotIn(f'"{word}"', json.dumps(agents))
        plan = gaie_router.route("build a new system", environ=self.env)
        for name, edit in (("21 roles", lambda a: a["team"].append("extra-engineer")),
                           ("unknown role", lambda a: a["team"].__setitem__(0, "nobody")),
                           ("lean above the maximum", lambda a: a["concurrency"]["classes"]["lean"].__setitem__("limit", 21)),
                           ("no work classes", lambda a: a["concurrency"].pop("classes"))):
            broken = copy.deepcopy(plan)
            edit(broken["agents"])
            with self.subTest(name), self.assertRaises(gaie_router.RouteError):
                gaie_router._enforce(broken)
        self.assertFalse((self.base / "home" / "projects").exists())
        # review-concurrency-20 CC20-7: a route plan carries a team block, the engines carry the team record;
        # the policy's claims say which is which, and the route block is not passed off as a record
        claims = [row["claim"] for row in POLICY["declared_vs_enforced"]["enforced_in_ci"]]
        route = [claim for claim in claims if "route plan" in claim]
        self.assertEqual(len(route), 1)
        self.assertIn("team block", route[0])
        self.assertIn("reviewer", route[0])
        self.assertNotIn("team record", route[0])
        record = [claim for claim in claims if "team record valid against this policy" in claim]
        self.assertEqual(len(record), 1)
        self.assertNotIn("route", record[0])
        with self.assertRaises(AgentTeamError):
            agent_team.check_team_record(plan["agents"])

    def test_passes_without_a_roster_still_carry_the_admission_rule(self):
        from engineering_os import gaie_router
        for command, intent in (("speed up Sadeed", "accelerate"), ("سرّع سديد", "accelerate"), ("audit Sadeed", "audit")):
            with self.subTest(command=command):
                plan = gaie_router.route(command, environ=self.env)
                agents = plan["agents"]
                self.assertEqual((plan["intent"], agents["team_policy"]["status"]), (intent, "no-roster"))
                self.assertNotIn("team", agents)
                self.assertEqual(agents["concurrency"]["classes"]["heavy"], agent_team.class_rules()["heavy"])
                self.assertEqual(agents["concurrency"]["admit"], agent_team.ADMIT_COMMAND)
        with mock.patch.object(gaie_router, "__package__", None):  # the vendored router names the copy beside itself
            for intent in ("build", "repair"):
                self.assertTrue(gaie_router._team_block(intent)["concurrency"]["admit"].startswith(
                    "python3 agent_team.py admit --class lean|heavy --running N"))

    def test_every_engine_plan_result_carries_the_team(self):
        from engineering_os import build_engine, requirements, upgrade_engine
        spec = build_spec()
        planned = build_engine.plan(spec)
        self.assertValidRecord(planned["team"], "build", "staffed")
        self.assertEqual(build_engine.engine("plan-app", {"spec": spec}, {})["team"], planned["team"])
        unready = build_engine.plan(requirements.parse("ابن نظاما جديدا"), allow_open_questions=True)
        self.assertEqual((unready["ready"], unready["team"]), (False, planned["team"]))
        fixture = ROOT / "tests" / "fixtures" / "upgrade" / "taskapp"
        audit = upgrade_engine.upgrade(fixture, command="Audit the task management system", workdir=self.base / "audit",
                                       now=1_800_000_000, environ=self.env)
        self.assertEqual(audit["status"], "audited")
        self.assertValidRecord(audit["team"], "audit", "no-roster")
        self.assertEqual(audit["plan"]["team"], audit["team"])
        target = self.base / "tool"
        target.mkdir()
        (target / "tool.py").write_text("def run():\n    return 1\n", encoding="utf-8")
        for command, intent, status in (("Upgrade the tool", "upgrade", "staffed"), ("speed up the tool", "accelerate", "no-roster")):
            with self.subTest(command=command):
                report = upgrade_engine.upgrade(target, command=command, workdir=self.base / intent, now=1_800_000_000,
                                                environ=self.env)
                self.assertEqual((report["status"], report["route"]["intent"]), ("blocked", intent))  # no test suite
                self.assertValidRecord(report["team"], intent, status)
                self.assertEqual(report["plan"]["team"], report["team"])
                saved = json.loads((pathlib.Path(report["run_dir"]) / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["team"], report["team"])

    def test_engines_refuse_a_broken_policy(self):
        from engineering_os import build_engine, upgrade_engine
        with mock.patch.object(agent_team, "load_policy", side_effect=AgentTeamError("session_limit: 25")):
            with self.assertRaisesRegex(build_engine.BuildError, "agent-team policy refused: session_limit"):
                build_engine.plan(build_spec())
            with self.assertRaisesRegex(upgrade_engine.UpgradeError, "agent-team policy refused: session_limit"):
                upgrade_engine._team_record("upgrade")


def concurrency_generator():
    import importlib.util
    spec = importlib.util.spec_from_file_location("agent_team_concurrency", ROOT / "scripts" / "agent_team_concurrency.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConcurrencyEvidenceTests(unittest.TestCase):
    """docs/evidence/gaie-20-layers/agent-team-concurrency.json: host facts measured by its command, policy
    arithmetic recomputed here, the orchestrator observations of the policy."""

    @classmethod
    def setUpClass(cls):
        cls.gen = concurrency_generator()
        cls.path = ROOT / cls.gen.EVIDENCE
        cls.text = cls.path.read_text(encoding="utf-8")
        cls.doc = json.loads(cls.text)

    def test_bound_to_its_sources_and_reproduced_from_its_host_facts(self):
        self.assertEqual(self.doc["sources"], self.gen.sources(), f"sources changed: run `{self.gen.COMMAND}`")
        self.assertEqual(self.doc, self.gen.evidence(self.doc["host"], self.doc["recorded_at"]))
        self.assertEqual(self.gen.check(), [])
        self.assertEqual((self.doc["policy"]["version"], self.doc["policy"]["sha256"]), (POLICY["policy_version"], digest(POLICY)))
        self.assertEqual(self.doc["observed"], POLICY["concurrency"]["observed"])
        four = next(row for row in self.doc["limits_by_cpus"] if row["cpus"] == 4)
        self.assertEqual(four, {"cpus": 4, "lean": 20, "heavy": 8, "heavy_load_ceiling": 6.0, "workflow_runner": 2})
        self.assertEqual([row["resume_limit"] for row in self.doc["quota_back_off"]], [9, 4, 2, 1, 1])
        self.assertTrue(all(row["lean"] <= 20 and row["heavy"] <= 20 for row in self.doc["limits_by_cpus"]))

    def test_labelled_measured_and_public_safe(self):
        doc = self.doc
        self.assertEqual((doc["schema"], doc["layer"], doc["simulated"], doc["model_calls"], doc["agents_started"], doc["network"]),
                         ("gaie.agent-team-concurrency/1", "L03", False, 0, 0, "none"))
        self.assertEqual((doc["produced_by"], doc["checked_by"]), (self.gen.COMMAND, self.gen.CHECK))
        self.assertRegex(doc["recorded_at"], r"^2026-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        host = doc["host"]
        self.assertEqual(set(host), {"cpus", "load1", "mem_available_mib", "how"})
        self.assertIsInstance(host["cpus"], int)
        self.assertIn("measured by this command", host["how"])
        for phrase in ("No agent was started", "not a measured throughput optimum", "policy floors", "frozen .claude/settings.json",
                       "CI does not re-measure the host facts"):
            self.assertTrue(any(phrase in claim for claim in doc["claims_not_made"]), phrase)
        for needle in ("/tmp/", "/home/", "/root/", "/Users/", str(ROOT)):
            self.assertNotIn(needle, self.text)

    def test_a_drifted_file_is_reported_and_record_writes_a_checkable_file(self):
        with tempfile.TemporaryDirectory(prefix="gaie-atc-") as folder:
            out = pathlib.Path(folder) / "evidence.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.gen.main(["record", "--out", str(out)]), 0)
            fresh = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(fresh["sources"], self.gen.sources())
            self.assertEqual(fresh, self.gen.evidence(fresh["host"], fresh["recorded_at"]))
            self.assertEqual(self.gen.check(out), [])
            fresh["admission_on_this_host"]["heavy_first"]["limit"] = 21
            out.write_text(json.dumps(fresh), encoding="utf-8")
            self.assertEqual(self.gen.check(out), ["a derived figure differs from a recomputation over the recorded host facts"])
            fresh["sources"]["engineering_os/agent_team.py"] = "0" * 64
            out.write_text(json.dumps(fresh), encoding="utf-8")
            self.assertIn("sources changed", self.gen.check(out)[0])
        with self.assertRaises(AgentTeamError):
            self.gen.evidence(dict(self.doc["host"], cpus=0), self.doc["recorded_at"])
        with self.assertRaises(AgentTeamError):
            self.gen.evidence(self.doc["host"], "yesterday")

    def test_ci_claims_the_recomputation_only_and_declares_the_host_facts(self):
        """review-concurrency-20 CC20-5: CI recomputes derived figures; it cannot tell measured host facts from invented ones."""
        evidence_file = self.gen.EVIDENCE
        split = POLICY["declared_vs_enforced"]
        enforced = [row["claim"] for row in split["enforced_in_ci"] if evidence_file in row["claim"]]
        self.assertEqual(len(enforced), 1)
        self.assertIn("recomputed in CI from the host facts it records", enforced[0])
        self.assertNotIn("measured", enforced[0])
        declared = [row for row in split["declared_only"] if evidence_file in row["claim"]]
        self.assertEqual(len(declared), 1)
        self.assertIn("recorded_at", declared[0]["claim"])
        self.assertIn("invented facts", declared[0]["why"])
        # the declared limit, pinned: a file with invented host facts and the same label passes the check
        invented = self.gen.evidence({"cpus": 64, "load1": 0.0, "mem_available_mib": 999999}, self.doc["recorded_at"])
        self.assertEqual(invented["host"]["how"], self.doc["host"]["how"])
        with tempfile.TemporaryDirectory(prefix="gaie-atv-") as folder:
            path = pathlib.Path(folder) / "evidence.json"
            path.write_text(json.dumps(invented), encoding="utf-8")
            self.assertEqual(self.gen.check(path), [])
        self.assertIn("cannot tell measured facts from invented ones", (ROOT / "scripts/agent_team_concurrency.py").read_text(encoding="utf-8"))


class DriftTests(unittest.TestCase):
    def test_orchestrator_constants_come_from_the_policy(self):
        self.assertEqual(orchestrator.MAX_AGENTS, POLICY["session_limit"])
        self.assertEqual(orchestrator.AGENTS_PER_CPU, POLICY["concurrency"]["agents_per_cpu"])
        self.assertEqual(orchestrator.START_AGENTS, POLICY["concurrency"]["start"])
        source = (ROOT / "engineering_os/orchestrator.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, re.compile(r"^(?:MAX_AGENTS|AGENTS_PER_CPU|START_AGENTS) = \d", re.M))
        self.assertIn("agent_team.load_policy", source)
        # reading the policy added no key to the plan body: the pinned twenty-role plan digest still holds
        self.assertEqual(orchestrator.plan("gaie-20-layer", now=NOW)["plan_sha256"],
                         SCENARIO_H["simulated_20_agent_schedule"]["plan_sha256"])

    def test_router_maximum_equals_the_session_limit(self):
        routes = json.loads((ROOT / "governance/policies/gaie-routes.json").read_text(encoding="utf-8"))
        self.assertEqual(routes["max_agents"], POLICY["session_limit"])

    def test_reviewer_rule_matches_the_orchestrator(self):
        self.assertEqual(POLICY["review"]["testing_reviewers"], list(orchestrator.PANEL_CANDIDATES["testing"]))
        self.assertEqual(POLICY["review"]["approvals"], list(orchestrator.CAPACITIES))
        for rid in ROLE_IDS:
            with self.subTest(role=rid):
                expected = orchestrator.review_assignment({"id": "t", "role": rid})["reviewer"]
                self.assertEqual(reviewer_for(rid), expected)
                self.assertNotEqual(reviewer_for(rid), rid)
        with self.assertRaises(AgentTeamError):
            reviewer_for("nobody")

    def test_consumers_read_the_policy(self):
        self.assertTrue(POLICY["consumers"])
        for row in POLICY["consumers"]:
            with self.subTest(file=row["file"]):
                self.assertIn("agent_team", (ROOT / row["file"]).read_text(encoding="utf-8"))


class StaffingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.twenty = orchestrator.plan("gaie-20-layer", now=NOW)
        cls.spec = orchestrator.plan(SPEC, now=NOW)

    def test_twenty_role_plan_staffs_everyone(self):
        result = check_staffing(self.twenty, "build")
        self.assertEqual([row["role"] for row in result["staffed"]], list(ROLE_IDS))
        self.assertEqual((result["omitted"], result["agents"], result["counts"]["staffed"]), ([], 20, 20))
        self.assertEqual(check_staffing(dict(self.twenty, intent="upgrade"))["counts"]["staffed"], 20)

    def test_spec_plan_lists_omitted_roles_with_reasons(self):
        result = check_staffing(self.spec, "build")
        staffed = [row["role"] for row in result["staffed"]]
        self.assertEqual(staffed, ["chief-engineering-architect", "master-build-engine-engineer",
                                   "enterprise-security-privacy-engineer", "testing-self-healing-engineer",
                                   "github-integration-release-engineer"])
        self.assertEqual((len(result["staffed"]), len(result["omitted"])), (5, 15))
        self.assertEqual(sorted(staffed + [row["role"] for row in result["omitted"]]), sorted(ROLE_IDS))
        self.assertTrue(all(isinstance(row["reason"], str) and row["reason"].strip() for row in result["omitted"]))
        reasons = {row["role"]: row["reason"] for row in result["omitted"]}
        self.assertIn("independent reviewer", reasons["independent-assurance-engineer"])
        self.assertEqual(reasons["cinematic-production-engineer"], POLICY["omission"]["default_reason"])
        declared = check_staffing(dict(self.spec, omitted=[{"role": "cinematic-production-engineer",
                                                            "reason": "the specification has no media work"}]), "build")
        self.assertIn({"role": "cinematic-production-engineer", "reason": "the specification has no media work"},
                      declared["omitted"])
        record = check_staffing({"intent": "upgrade", "roles": ["master-upgrade-engine-engineer", "independent-assurance-engineer"]})
        self.assertEqual((record["counts"]["staffed"], record["counts"]["omitted"]), (2, 18))

    def test_staffing_fails_closed(self):
        task = self.twenty["tasks"][0]
        self_review = dict(task, review=dict(task["review"], reviewer=task["role"]))
        nineteen = list(ROLE_IDS[:19])
        trimmed = mutated(rosters__build=[r for r in ROLE_IDS if r != "gpu-3d-digital-twin-engineer"])
        cases = {
            "21 agents": (dict(self.twenty, agents=self.twenty["agents"] + [dict(self.twenty["agents"][0], id="extra")]), {}),
            "unknown task role": (dict(self.spec, tasks=self.spec["tasks"] + [dict(self.spec["tasks"][0], role="nobody")]), {}),
            "unknown listed role": ({"roles": ["nobody", "independent-assurance-engineer"]}, {}),
            "self review": (dict(self.twenty, tasks=[self_review] + self.twenty["tasks"][1:]), {}),
            "no intent": (self.spec, {"intent": None}),
            "intent without roster": (self.spec, {"intent": "release"}),
            "role outside the roster": (self.twenty, {"policy": trimmed}),
            "omitted role that works": (dict(self.spec, omitted=[{"role": "chief-engineering-architect", "reason": "x"}]), {}),
            "omitted without reason": (dict(self.spec, omitted=[{"role": "cinematic-production-engineer", "reason": " "}]), {}),
            "omitted twice": (dict(self.spec, omitted=[{"role": "cinematic-production-engineer", "reason": "a"}] * 2), {}),
            "no reviewer at all": ({"roles": ["chief-engineering-architect"]}, {}),
            "policy differs from the registry": (self.spec, {"policy": mutated(roles=nineteen, rosters__build=nineteen,
                                                                              rosters__upgrade=nineteen)}),
            "not a plan": ([], {}),
        }
        for name, (plan, options) in cases.items():
            options = dict({"intent": "build"}, **options)
            with self.subTest(name), self.assertRaises(AgentTeamError):
                check_staffing(plan, options.pop("intent"), **options)


class DeclaredTests(unittest.TestCase):
    def test_declared_versus_enforced_names_real_tests(self):
        section = POLICY["declared_vs_enforced"]
        names = [name for row in section["enforced_in_ci"] for name in row["tests"]]
        self.assertTrue(names)
        trees = {}
        for name in names:
            _, module, cls, method = name.split(".")
            path = ROOT / "tests" / f"{module}.py"
            with self.subTest(test=name):
                self.assertTrue(path.is_file())
                tree = trees.setdefault(path, ast.parse(path.read_text(encoding="utf-8")))
                classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
                self.assertIn(cls, classes)
                self.assertIn(method, {node.name for node in classes[cls].body if isinstance(node, ast.FunctionDef)})

    def test_declared_only_states_what_is_not_enforced(self):
        declared = " ".join(row["claim"] + " " + row["why"] for row in POLICY["declared_vs_enforced"]["declared_only"])
        for phrase in ("live session starts the team", "the role it claims", "Live concurrency", ".claude/settings.json",
                       "frozen", "inside its work item's paths"):
            self.assertIn(phrase, declared)


class SpecialistTests(unittest.TestCase):
    def test_definition_and_mirror(self):
        source, mirror = ROOT / SPECIALIST, ROOT / ".claude" / SPECIALIST
        self.assertEqual(source.read_bytes(), mirror.read_bytes())
        self.assertNotRegex(source.name, r"^swarm-")
        text = source.read_text(encoding="utf-8")
        config = front_matter(text)
        self.assertEqual(set(config), {"name", "description", "tools", "disallowedTools"})
        self.assertEqual(config["name"], "gaie-specialist")
        self.assertEqual(config["tools"].split(", "), ["Read", "Grep", "Glob", "Edit", "Write", "Bash"])
        self.assertTrue({"Agent", "Skill", "WebFetch", "WebSearch", "mcp__*"} <= set(config["disallowedTools"].split(", ")))
        self.assertLessEqual(len(text), 2600, "keep the definition lean: every session pays its tokens")
        for phrase in ("governance/policies/agent-team.json", "agent_team role", "reviewer", "owns"):
            self.assertIn(phrase, text)
        card = role_card("master-build-engine-engineer")
        self.assertEqual(card["reviewer"], "independent-assurance-engineer")
        self.assertEqual(card["owns"], next(r["owns"] for r in REGISTRY["roles"] if r["id"] == "master-build-engine-engineer"))
        self.assertEqual(card["rosters"], ["build", "upgrade"])
        self.assertEqual(role_card("independent-assurance-engineer")["reviewer"], "testing-self-healing-engineer")
        with self.assertRaises(AgentTeamError):
            role_card("nobody")


class StandaloneTests(unittest.TestCase):
    def test_module_imports_only_the_standard_library(self):
        tree = ast.parse((ROOT / "engineering_os/agent_team.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative import: the file is vendored alone")
                imported.add(node.module.split(".")[0])
            elif isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
        self.assertLessEqual(imported, {"argparse", "hashlib", "json", "os", "pathlib", "re", "shlex", "sys"})

    def test_an_install_without_the_files_raises_not_installed(self):
        with tempfile.TemporaryDirectory() as folder:
            engine = pathlib.Path(folder) / "engine"
            engine.mkdir()
            shutil.copyfile(ROOT / "engineering_os/agent_team.py", engine / "agent_team.py")
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import agent_team\n"
                    "try:\n    agent_team.load_policy()\nexcept agent_team.PolicyNotInstalled as error:\n    print('not-installed', error)")
            run = subprocess.run([sys.executable, "-I", "-c", code, str(engine)], capture_output=True, text=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("not-installed agent-team.json is not installed", run.stdout)

    def test_vendored_copy_finds_its_policy_beside_itself(self):
        with tempfile.TemporaryDirectory() as folder:
            engine = pathlib.Path(folder) / "engine"
            engine.mkdir()
            for source, name in (("engineering_os/agent_team.py", "agent_team.py"),
                                 ("governance/policies/agent-team.json", "agent-team.json"),
                                 ("governance/agent-roles.json", "agent-roles.json")):
                shutil.copyfile(ROOT / source, engine / name)
            command = [sys.executable, "-I", str(engine / "agent_team.py"), "show", "--intent", "upgrade", "--cpus", "4", "--json"]
            run = subprocess.run(command, capture_output=True, text=True, cwd=folder, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            team = json.loads(run.stdout)
            self.assertEqual((team["size"], team["concurrency"]["effective"], team["concurrency"]["start"]), (20, 8, 4))
            self.assertEqual(team["policy_sha256"], digest(POLICY))
            (engine / "agent-roles.json").unlink()
            missing = subprocess.run(command, capture_output=True, text=True, cwd=folder, timeout=60)
            self.assertEqual(missing.returncode, 2)
            self.assertIn("agent-roles.json is not installed", missing.stderr)


class CliTests(unittest.TestCase):
    def run_main(self, *argv):
        return run_cli(*argv)

    def test_show_check_role_and_evidence(self):
        code, out, _ = self.run_main("show", "--intent", "build", "--cpus", "4")
        self.assertEqual(code, 0)
        self.assertIn("20 roles, 0 omitted", out)
        self.assertIn("session limit 20, effective 8, start 4, workflow runner 2", out)
        code, out, _ = self.run_main("show", "--cpus", "4", "--runner", "workflow", "--json")
        self.assertEqual((code, json.loads(out)["concurrency"]["effective"]), (0, 2))
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "plan.json"
            path.write_text(json.dumps(orchestrator.plan(SPEC, now=NOW)), encoding="utf-8")
            code, out, _ = self.run_main("check", str(path), "--intent", "build", "--json")
            self.assertEqual((code, json.loads(out)["counts"]["staffed"]), (0, 5))
            code, _, err = self.run_main("check", str(path))
            self.assertEqual(code, 2)
            self.assertIn("name the intent", err)
        code, out, _ = self.run_main("role", "adaptive-agent-orchestration-engineer")
        self.assertEqual(code, 0)
        self.assertIn("reviewer independent-assurance-engineer", out)
        self.assertEqual(self.run_main("role", "nobody")[0], 2)
        self.assertEqual(self.run_main("evidence")[0], 0)
        self.assertEqual(self.run_main("show", "--intent", "release")[0], 2)


class WiringTests(unittest.TestCase):
    def test_owner_facing_texts_name_the_policy(self):
        for path in ("AGENTS.md", "skills/gaie-master-router/SKILL.md", "skills/gaie-build/SKILL.md",
                     "skills/gaie-upgrade/SKILL.md", "prompts/MASTER_BUILD.md", "prompts/MASTER_UPGRADE.md"):
            with self.subTest(path=path):
                self.assertIn("governance/policies/agent-team.json", (ROOT / path).read_text(encoding="utf-8"))

    def test_build_and_upgrade_skills_carry_the_team_step(self):
        for skill, first in (("gaie-build", "3. Staff the build with the standing team of"),
                             ("gaie-upgrade", "4. Staff an upgrade route (`intent: upgrade`) with the standing team of")):
            source, mirror = ROOT / "skills" / skill / "SKILL.md", ROOT / ".claude" / "skills" / skill / "SKILL.md"
            with self.subTest(skill=skill):
                self.assertEqual(source.read_bytes(), mirror.read_bytes(), "re-run the bootstrap install")
                text = source.read_text(encoding="utf-8")
                start = text.index(first)
                following = re.search(r"\n\d+\. ", text[start + len(first):])
                step = text[start:start + len(first) + following.start()]
                self.assertIn("(Team step)", step)
                for phrase in ("governance/policies/agent-team.json", "`agents.team`", "omitted with a reason",
                               "`gaie-specialist` agent", "reviewer, never the role itself", "`agents.concurrency.admit`",
                               "`hub.py` or\n   `gaie_router.py` that made the plan" if skill == "gaie-upgrade"
                               else "`hub.py` or `gaie_router.py` that made the plan",
                               "`--class heavy`", "a full\n   suite" if skill == "gaie-upgrade" else "runs a full suite",
                               "`--class lean`", "`--running`", "exit 0", "rate-limit", "`--resume-from N`",
                               "`memory unknown`", "start no agent", "one at a time in this",
                               "`agents.reviewers` names it, that role's"):
                    self.assertIn(phrase, step)
                self.assertNotIn("no larger than `effective`", text)
                self.assertEqual(step.count("Team step"), 1)
        # every flag the skills name is a flag the admit command accepts
        code, out, _ = run_cli("admit", "--class", "heavy", "--running", "0", "--resume-from", "4", "--json")
        self.assertIn(code, (0, 1))  # admitted or held by a live gate; never a usage error
        self.assertEqual((json.loads(out)["work_class"], json.loads(out)["limit"]), ("heavy", 2))

    def test_the_spec_states_the_model_the_facts_and_what_stays_declared(self):
        text = (ROOT / "docs/specs/gaie-20-layers/AGENT_TEAM.md").read_text(encoding="utf-8")
        self.assertIn(f"(version {POLICY['policy_version']})", text)
        for phrase in ("| `lean` |", "| `heavy` |", "**Quota rule.**", "Never start a model-backed agent to test concurrency",
                       "orchestrator-observed-2026-11-28", "08:36Z", "08:57Z", "1.76 at 08:37Z", "1.79 at 11:50Z",
                       "docs/evidence/gaie-20-layers/agent-team-concurrency.json", "python3 scripts/agent_team_concurrency.py record",
                       "CI enforces the policy and the plan records", "A live session's actual spawning remains declared",
                       ".claude/settings.json", "not a measured throughput optimum"):
            self.assertIn(phrase, text)

    def test_hub_team_command_passes_through_to_the_loader(self):
        run = lambda *args: subprocess.run([sys.executable, "hub.py", "team", *args], capture_output=True, text=True,
                                           cwd=ROOT, timeout=60)
        done = run("show", "--intent", "build", "--cpus", "4", "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        shown = json.loads(done.stdout)
        self.assertEqual((shown["size"], shown["concurrency"]["effective"], shown["roles"]),
                         (20, 8, POLICY["rosters"]["build"]))
        default = run()
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertIn("intent build: 20 roles", default.stdout)
        refused = run("show", "--intent", "release")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no standing team", refused.stderr)


if __name__ == "__main__":
    unittest.main()
