"""Pure bridge contract checks and opt-in execution of the pinned private runtime."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from engineering_os import mock_bridge as bridge
from engineering_os import orchestration


ROLE_IDS = {"architecture", "development", "ai-integration", "database", "security", "qa", "devops"}
PRIVATE_RUNTIME = os.environ.get("GAIE_MOCK_TEST_RUNTIME")
ROOT = Path(__file__).resolve().parents[1]


def concurrency_fixture():
    return {
        "runId": "synthetic-seven-role-concurrency",
        "mode": "mock",
        "roles": dict.fromkeys(ROLE_IDS, "succeeded"),
        "mockToolInvocations": 7,
        "peakConcurrentMockToolInvocations": 7,
        "modelInvocations": 0,
        "liveCorporateConnections": 0,
    }


class MockBridgeContractTests(unittest.TestCase):
    def test_manifest_covers_exactly_the_seven_runtime_roles(self):
        manifest = bridge.load_manifest()
        self.assertEqual(set(manifest["roles"]), ROLE_IDS)
        self.assertIn("scripts/verify-concurrency.mjs", manifest["files"])
        self.assertIn("scripts/demo.mjs", manifest["files"])
        registry = json.loads((ROOT / "governance/agent-roles.json").read_text(encoding="utf-8"))
        specialists = {role["id"] for role in registry["roles"]}
        for binding in manifest["roles"].values():
            self.assertIn(binding["specialist"], specialists)
            self.assertIn(binding["coordination"], orchestration.ROLES)

    def test_manifest_rejects_swapping_two_valid_role_bindings(self):
        manifest = bridge.load_manifest()
        roles = manifest["roles"]
        roles["architecture"], roles["qa"] = roles["qa"], roles["architecture"]
        with tempfile.TemporaryDirectory() as temporary:
            alternate = Path(temporary) / "engineering-mock.json"
            alternate.write_text(json.dumps(manifest), encoding="utf-8")
            with mock.patch.object(bridge, "DESCRIPTOR", alternate):
                with self.assertRaisesRegex(bridge.BridgeError, "(?i)role mapping"):
                    bridge.load_manifest()

    def test_verifies_seven_mock_role_results(self):
        result = concurrency_fixture()
        roles = bridge.load_manifest()["roles"]
        self.assertEqual(bridge.verify_fixture("concurrency", result, roles), result)

    def test_rejects_live_counters_wrong_mode_and_mismatched_role_results(self):
        roles = bridge.load_manifest()["roles"]
        invalid = (
            None,
            [],
            {},
            {**concurrency_fixture(), "mode": "live"},
            {**concurrency_fixture(), "modelInvocations": 1},
            {**concurrency_fixture(), "modelInvocations": False},
            {**concurrency_fixture(), "liveCorporateConnections": 1},
            {**concurrency_fixture(), "peakConcurrentMockToolInvocations": 6},
            {**concurrency_fixture(), "mockToolInvocations": "7"},
            {**concurrency_fixture(), "roles": {"other": "succeeded"}},
            {**concurrency_fixture(), "roles": {**concurrency_fixture()["roles"], "qa": "failed"}},
        )
        for result in invalid:
            with self.subTest(result=result), self.assertRaises(bridge.BridgeError):
                bridge.verify_fixture("concurrency", result, roles)

    def test_demo_must_prove_retry_handoff_and_no_replay(self):
        roles = bridge.load_manifest()["roles"]
        tasks = {
            name: {"status": "succeeded", "attempts": 2 if name == "implementation" else 1}
            for name in ("design", "model", "schema", "implementation", "defensive-review", "acceptance", "rollout")
        }
        expected = {
            "discoveredTools": 7,
            "tasks": tasks,
            "peakParallelToolCalls": 3,
            "handoffs": 4,
            "toolCallsBeforeResume": 8,
            "newToolCallsOnResume": 0,
        }
        self.assertEqual(bridge.verify_fixture("demo", expected, roles), expected)
        invalid = (
            {**expected, "handoffs": 3},
            {**expected, "newToolCallsOnResume": 1},
            {**expected, "tasks": {**tasks, "implementation": {"status": "succeeded", "attempts": 1}}},
        )
        for result in invalid:
            with self.subTest(result=result), self.assertRaises(bridge.BridgeError):
                bridge.verify_fixture("demo", result, roles)

    def test_cli_has_no_live_mode(self):
        result = subprocess.run(
            [sys.executable, "-m", "engineering_os.mock_bridge",
             "--runtime", "unused-runtime", "--state-dir", "unused-state", "--mode", "live"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized arguments: --mode live", result.stderr)

    def test_refuses_state_within_a_git_worktree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "repo"
            repo.mkdir(mode=0o700)
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True, timeout=10)
            state = repo / "private-state"
            state.mkdir(mode=0o700)
            runtime = root / "runtime"
            runtime.mkdir(mode=0o700)
            with self.assertRaisesRegex(bridge.BridgeError, "(?i)git|worktree"):
                bridge.run(runtime, state)
            self.assertEqual(list(state.iterdir()), [])


@unittest.skipUnless(PRIVATE_RUNTIME, "Explicit pinned private runtime is required")
class PrivateMockBridgeExecutionTests(unittest.TestCase):
    def test_execute_verified_private_runtime_and_reject_tampering(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = Path(PRIVATE_RUNTIME).resolve()
            state = root / "state"
            state.mkdir(mode=0o700)
            result = bridge.run(source, state)
            self.assertEqual(result["status"], "HUB_MOCK_VERIFIED")
            self.assertEqual(set(result["roles"]), ROLE_IDS)
            self.assertTrue(all(role["status"] == "succeeded" for role in result["roles"].values()))
            self.assertEqual(result["peak_concurrency"], 7)
            self.assertEqual(result["model_invocations"], 0)
            self.assertEqual(result["corporate_connections"], 0)

            runtime = root / "runtime"
            for name in bridge.load_manifest()["files"]:
                destination = runtime / name
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                shutil.copyfile(source / name, destination)
            changed = runtime / "scripts/verify-concurrency.mjs"
            changed.write_text("throw new Error('unreviewed fixture');\n", encoding="utf-8")
            with self.assertRaisesRegex(bridge.BridgeError, "(?i)hash|digest|integrity|pin"):
                bridge.run(runtime, state)


if __name__ == "__main__":
    unittest.main()
