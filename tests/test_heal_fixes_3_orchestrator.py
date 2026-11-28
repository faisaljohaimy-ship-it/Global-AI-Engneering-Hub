"""Follow-up fix recheck-heal-2 g residual: lifecycle() with an unhashable task role.

heal-fixes-2 (g) made review_assignment and the engine raise OrchestratorError for malformed
role documents and task fields, but ``Lifecycle.__init__`` still looked the task's role up with
``task["role"] in by_id``: a list or dict role raised a bare ``TypeError: unhashable type`` from
the Python API. The role is now checked to be a string first. The plan digest that
docs/evidence/gaie-20-layers/scenario-h.json pins does not change (plan() is untouched).

State lives in temporary directories only; nothing is executed.
"""

import copy
import json
import pathlib
import tempfile
import unittest

from engineering_os.orchestrator import LifecycleError, OrchestratorError, lifecycle, plan

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOW = "2026-11-28T06:00:00Z"
ROLE = "master-build-engine-engineer"


class LifecycleRoleTypeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="gaie-hf3g-")
        self.addCleanup(folder.cleanup)
        self.state = pathlib.Path(folder.name) / "state"
        self.task = plan({"goal": "g", "tasks": [{"id": "a", "paths": ["workspace/x/a"], "role": ROLE}]}, now=NOW)["tasks"][0]

    def test_a_role_that_is_not_a_string_raises_the_module_error(self):
        for role in (["x"], {"a": 1}, [ROLE], {ROLE: 1}, None, 7, 1.5, True, (ROLE,), b"master-build-engine-engineer"):
            with self.subTest(role=role):
                task = dict(copy.deepcopy(self.task), role=role)
                with self.assertRaises(OrchestratorError) as caught:
                    lifecycle(task, state_dir=self.state)
                self.assertNotIsInstance(caught.exception, LifecycleError)
                self.assertIn("lifecycle: a plan task", str(caught.exception))
                self.assertFalse(self.state.exists(), "nothing may be created for a refused task")

    def test_an_unknown_string_role_is_refused_as_before(self):
        with self.assertRaises(OrchestratorError):
            lifecycle(dict(copy.deepcopy(self.task), role="no-such-role"), state_dir=self.state)
        self.assertFalse(self.state.exists())

    def test_a_planned_task_still_enqueues(self):
        run = lifecycle(self.task, state_dir=self.state)
        self.assertEqual(run.task["role"], ROLE)

    def test_the_scenario_h_plan_digest_is_unchanged(self):
        evidence = json.loads((ROOT / "docs" / "evidence" / "gaie-20-layers" / "scenario-h.json").read_text(encoding="utf-8"))
        simulated = evidence["simulated_20_agent_schedule"]
        self.assertEqual(simulated["plan_sha256"], plan("gaie-20-layer", now="2026-11-28T06:36:23Z")["plan_sha256"])


if __name__ == "__main__":
    unittest.main()
