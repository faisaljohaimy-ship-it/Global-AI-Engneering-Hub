"""Check Codex branch and agent metadata against canonical routing gates."""

from copy import deepcopy
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

from engineering_os import agent_team, gaie_router, master_docs
from scripts import gaie_bootstrap, gaie_codex_route


ROOT = pathlib.Path(__file__).resolve().parents[2]


class CodexRouteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.lab = pathlib.Path(temporary.name).resolve()
        self.env = {"GAIE_HOME": str(self.lab / "gaie")}

    def canonical(self, text, **kwargs):
        return gaie_router.route(text, environ=self.env, **kwargs)

    def codex(self, text, **kwargs):
        return gaie_codex_route.route(text, environ=self.env, **kwargs)

    def assert_canonical_plan_matches(self, actual, expected):
        if expected["status"] == "routed" and expected["agents"]["team_policy"]["status"] == "loaded":
            actual = deepcopy(actual)
            native_types = actual["agents"].pop("native_agent_types")
            specialist = agent_team.team_record(expected["intent"])["spawn"]["agent_type"]
            names = {
                agent: tomllib.loads((ROOT / ".codex/agents" / f"{agent}.toml").read_text())["name"]
                for agent in (specialist, "gaie-verifier")
            }
            self.assertEqual(native_types, names)
            self.assertNotIn("native_agent_types", expected["agents"])
        self.assertEqual(actual, expected)

    def test_upgrade_performance_repair_media_and_multiple_targets_preserve_canonical_gates(self):
        commands = ("طور سديد بالكامل", "سرّع سديد", "أصلح أخطاء سديد", "طور فيديوهات سديد", "طور جميع مشاريعي")
        for text in commands:
            with self.subTest(text=text):
                expected = self.canonical(text)
                actual = self.codex(text)
                self.assertFalse(actual["write_allowed"])
                self.assertTrue(actual["blockers"])
                self.assertGreater(len(actual["targets"]), 0)
                for target in expected["targets"]:
                    scope = target["execution_scope"]
                    suffix = f"gaie-{expected['intent']}-{target['id']}"
                    self.assertEqual(scope["branch"], f"claude/{suffix}")
                    scope["branch"] = f"codex/{suffix}"
                self.assert_canonical_plan_matches(actual, expected)

    def test_build_audit_release_and_clarification_preserve_canonical_gates(self):
        for text in ("ابنِ نظامًا جديدًا", "افحص سديد", "انشر سديد", "طور بلتكس"):
            with self.subTest(text=text):
                self.assert_canonical_plan_matches(self.codex(text), self.canonical(text))

    def test_unrecognized_canonical_branch_suggestion_fails_closed(self):
        text = "طور سديد بالكامل"
        plan = self.canonical(text)
        plan["targets"][0]["execution_scope"]["branch"] = "claude/another-lane"
        with mock.patch.object(gaie_router, "route", return_value=plan):
            with self.assertRaisesRegex(gaie_router.RouteError, "Unexpected canonical branch"):
                self.codex(text)

    def test_cli_keeps_the_canonical_project_and_blockers(self):
        text = "طور سديد بالكامل"
        result = subprocess.run(
            [sys.executable, "-B", "-m", "scripts.gaie_codex_route", text],
            cwd=ROOT, env={**os.environ, **self.env}, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(json.loads(result.stdout), self.codex(text))

    def test_portable_cli_uses_the_canonical_sibling_without_the_hub_on_its_path(self):
        project = self.lab / "portable"
        layout = project / ".agents"
        hub_master = master_docs.LAYOUTS["hub"]
        portable_master = master_docs.LAYOUTS["claude"]
        router = gaie_bootstrap.ENGINE_DIR + "gaie_codex_route.py"
        files = gaie_bootstrap.plan() | {
            router: "scripts/gaie_codex_route.py",
            portable_master["loader"]: hub_master["loader"],
            portable_master["manifest"]: hub_master["manifest"],
        }
        for relative, source in files.items():
            destination = layout / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, destination)
        result = subprocess.run(
            [sys.executable, "-B", str(layout / router), "--", "طور سديد بالكامل"],
            cwd=project, env={"PATH": os.defpath, "PYTHONSAFEPATH": "1", **self.env},
            capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout.decode())
        plan = json.loads(result.stdout)
        self.assertEqual(plan["execution_scope"]["branch"], "codex/gaie-upgrade-biz-pulse-ar")
        self.assertEqual(plan["execution_scope"], plan["targets"][0]["execution_scope"])
        self.assertEqual(plan["prompt_sha256"], self.codex("طور سديد بالكامل")["prompt_sha256"])
        self.assertEqual(plan["agents"]["native_agent_types"], self.codex("طور سديد بالكامل")["agents"]["native_agent_types"])
        self.assertFalse(plan["write_allowed"])

    def test_verified_workspace_requires_codex_branch_only_for_write_plan(self):
        source = self.lab / "source"
        worktree = self.lab / "worktree"
        source.mkdir(mode=0o700)

        def git(path, *argv):
            subprocess.run(["git", "-C", str(path), *argv], check=True, capture_output=True, timeout=10, umask=0o077)

        git(source, "init", "-q", "-b", "main")
        git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit",
            "--allow-empty", "-qm", "base")
        git(source, "remote", "add", "origin", "https://github.com/faisaljohaimy-ship-it/biz-pulse-ar.git")
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(source, "worktree", "add", "-qb", "codex/fixture-review", str(worktree))
        worktree.chmod(0o700)

        text = "طور سديد بالكامل"
        codex_plan = self.codex(text, workspace_path=worktree)
        self.assertTrue(codex_plan["targets"][0]["workspace_matches"])
        self.assertEqual(codex_plan["execution_scope"]["branch"], "codex/fixture-review")
        self.assert_canonical_plan_matches(codex_plan, self.canonical(text, workspace_path=worktree))
        self.assertFalse(codex_plan["write_allowed"])

        git(worktree, "branch", "-m", "claude/fixture-review")
        self.assertTrue(self.canonical(text, workspace_path=worktree)["targets"][0]["workspace_matches"])
        with self.assertRaisesRegex(gaie_router.RouteError, "dedicated codex/ worktree"):
            self.codex(text, workspace_path=worktree)
        audit = "افحص سديد"
        self.assertEqual(self.codex(audit, workspace_path=worktree), self.canonical(audit, workspace_path=worktree))
