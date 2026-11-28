"""Regression tests of the team-seams lane for engineering_os/agent_team.py (layer L03).

RT-1  classify(): a suite runner given a directory, a package, a config file or another
      non-target word next to one test id ran the whole suite but was classed lean.
RT-2  the quota resume count was bounded by the session limit only, so the workflow runner
      (min(cap, cpus - reserved)) accepted a count it could never have run.
RT-3  the staffing and team-record checkers crashed (TypeError, AttributeError, RecursionError)
      on malformed plans and records instead of refusing them with AgentTeamError.
Requests of review-concurrency-20: the owner-facing instructions bound waves by `effective` (the
heavy cap) alone, while lean work runs up to the session limit and every launch passes admit.
SPDX-License-Identifier: MIT
"""
import copy
import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import agent_team  # noqa: E402
from engineering_os.agent_team import AgentTeamError, classify  # noqa: E402

IDLE = {"cpus": 4, "load1": 0.0, "mem_available_mib": 65536}


class BareRunnerTests(unittest.TestCase):
    """RT-1: lean only when every word a suite runner gets names a test target."""

    def test_a_non_target_beside_a_test_id_is_heavy(self):
        for text in ("pytest tests/ tests/test_agent_team.py", "python3 -m pytest tests/test_a.py ../other",
                     "python3 -m unittest tests.test_agent_team tests", "pytest -c pytest.ini",
                     "python3 -m unittest tests.unit", "pytest --pyargs tests.helpers",
                     "pytest tests/test_a.py tests/integration"):
            with self.subTest(text=text):
                work, why = classify({"id": "t", "acceptance": text})
                self.assertEqual(work, "heavy")
                self.assertTrue(why.startswith("its acceptance runs '"), why)

    def test_the_reason_names_the_word_that_discovers_a_suite(self):
        self.assertEqual(classify({"id": "t", "acceptance": "pytest tests/ tests/test_agent_team.py"})[1],
                         "its acceptance runs 'pytest' with 'tests/', which is not a test id (it discovers a suite)")
        self.assertEqual(classify({"id": "t", "acceptance": "python3 -m pytest"})[1],
                         "its acceptance runs 'pytest' with no test id (a whole suite)")

    def test_targeted_commands_stay_lean(self):
        lean = ("no full suite, browser build or render in its acceptance")
        for text in ("python3 -m unittest tests.test_agent_team tests.test_gaie_router",
                     "python3 -m unittest -v tests.test_agent_team.WaveTests",
                     "pytest -k router tests/test_gaie_router.py", "pytest -c setup.cfg tests/test_a.py",
                     "nice -n 10 python3 -m unittest tests.test_layers tests.test_contracts > out.log",
                     "python3 -m unittest -v tests.test_a 2>&1 | tail -5",
                     "(cd sub && python3 -m unittest tests.test_a)", "pytest tests/unit/test_a.py::Case::test_x",
                     "use unittest.mock to patch the loader"):
            with self.subTest(text=text):
                self.assertEqual(classify({"id": "t", "acceptance": text}), ("lean", lean))


class ResumeBoundTests(unittest.TestCase):
    """RT-2: the count at the signal is bounded by the runner's own limit, not only the session limit."""

    def test_workflow_runner_refuses_a_count_it_could_not_have_run(self):
        # 4 CPUs: the workflow runner's limit is min(16, 4 - 2) = 2
        for count in (3, 20):
            with self.subTest(count=count), self.assertRaisesRegex(AgentTeamError, "from 0 to 2"):
                agent_team.class_limits(4, runner="workflow", quota={"state": "resumed", "running_at_signal": count})
        limits = agent_team.class_limits(4, runner="workflow", quota={"state": "resumed", "running_at_signal": 2})
        self.assertEqual((limits["total"], limits["quota"]["limit"]), (1, 1))

    def test_agent_runner_keeps_the_session_bound(self):
        limits = agent_team.class_limits(4, quota={"state": "resumed", "running_at_signal": 20})
        self.assertEqual(limits["total"], 10)
        with self.assertRaisesRegex(AgentTeamError, "from 0 to 20"):
            agent_team.class_limits(4, quota={"state": "resumed", "running_at_signal": 21})

    def test_admit_cli_refuses_the_workflow_overcount_as_json(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = agent_team.main(["admit", "--class", "lean", "--running", "0", "--runner", "workflow",
                                    "--resume-from", "20", "--json"])
        self.assertEqual((code, json.loads(out.getvalue())["admit"]), (2, False))
        self.assertIn("quota.running_at_signal: an integer from 0 to", err.getvalue())
        decision = agent_team.admit("lean", 0, IDLE, runner="workflow", quota={"state": "resumed", "running_at_signal": 2})
        self.assertTrue(decision["admit"])


class CheckerCrashTests(unittest.TestCase):
    """RT-3: malformed plans and records are refused with AgentTeamError, never a crash."""

    def task(self, **review):
        return {"id": "t1", "role": "master-build-engine-engineer",
                "review": dict({"reviewer": "independent-assurance-engineer"}, **review)}

    def test_staffing_refuses_bad_omitted_and_panel_values(self):
        plans = [{"intent": "build", "omitted": 3}, {"intent": "build", "omitted": None},
                 {"intent": "build", "omitted": {"role": "x"}},
                 {"intent": "build", "omitted": [{"role": ["x"], "reason": "r"}]},
                 {"intent": "build", "tasks": [self.task(panel=["chief-engineering-architect"])]},
                 {"intent": "build", "tasks": [self.task(panel={"seat": ["chief-engineering-architect"]})]},
                 {"intent": "build", "tasks": [self.task(panel="chief-engineering-architect")]}]
        for plan in plans:
            with self.subTest(plan=plan), self.assertRaises(AgentTeamError):
                agent_team.check_staffing(plan)

    def test_team_record_refuses_a_non_string_intent(self):
        record = agent_team.team_record("build")
        for intent in (["build"], {"build": 1}, None, 3):
            bad = copy.deepcopy(record)
            bad["intent"] = intent
            with self.subTest(intent=intent), self.assertRaisesRegex(AgentTeamError, "intent"):
                agent_team.check_team_record(bad)
        self.assertEqual(agent_team.check_team_record(copy.deepcopy(record)), record)

    def test_check_cli_refuses_a_deeply_nested_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("deep.json", "[" * 100_000), ("omitted.json", '{"intent": "build", "omitted": 3}')):
                path = pathlib.Path(tmp, name)
                path.write_text(text, encoding="utf-8")
                err = io.StringIO()
                with self.subTest(name=name), redirect_stdout(io.StringIO()), redirect_stderr(err):
                    self.assertEqual(agent_team.main(["check", str(path)]), 2)
                    self.assertTrue(err.getvalue().startswith("agent-team: "), err.getvalue())


class WordingTests(unittest.TestCase):
    """The instructions start agents through admit per work class, not in waves bounded by `effective`."""

    FILES = ("AGENTS.md", "skills/gaie-master-router/SKILL.md", ".claude/skills/gaie-master-router/SKILL.md",
             "prompts/MASTER_BUILD.md", "prompts/MASTER_UPGRADE.md")

    def test_every_instruction_names_admit_and_the_class_limits(self):
        for name in self.FILES:
            text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
            with self.subTest(file=name):
                self.assertNotIn("no larger than `effective`", text)
                self.assertNotIn("no wave larger than", text)
                self.assertRegex(text, r"admit`? (?:command )?allows its work class")
                self.assertRegex(text, r"heavy (?:work )?(?:\([^)]*\) )?up to (?:the host's )?`effective`")
                self.assertIn("session limit", text)


if __name__ == "__main__":
    unittest.main()
