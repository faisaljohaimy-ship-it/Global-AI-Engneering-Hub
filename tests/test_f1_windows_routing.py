"""Regression checks for advisory routing without POSIX execution primitives."""
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RoutingPortabilityTests(unittest.TestCase):
    def isolated(self, source):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", textwrap.dedent(source)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_one_powershell_override_per_event_keeps_the_isolated_dispatcher(self):
        plugin = ROOT / "plugins/gaie-universal"
        hooks = json.loads((plugin / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "UserPromptSubmit"})
        for event in hooks.values():
            group, = event
            handler, = group["hooks"]
            self.assertEqual(handler["commandWindows"], 'py -3 -I -S -B -X utf8 "$env:PLUGIN_ROOT/hooks/dispatch.py"')
            self.assertEqual(handler["command"], 'python3 -I -S -B "${PLUGIN_ROOT}/hooks/dispatch.py"')

    def test_hooks_load_but_no_posix_writes_are_allowed(self):
        self.isolated("""
            import os, sys, tempfile, unittest
            from pathlib import Path
            sys.path.insert(0, str(Path.cwd()))
            sys.modules.update(dict.fromkeys(("fcntl", "pwd", "resource")))
            from engineering_os import automatic_hooks, gaie_memory, gaie_router, memory, orchestration, workspace_policy
            check = unittest.TestCase()
            with tempfile.TemporaryDirectory() as folder:
                home = Path(folder) / "no-state"
                env = {"GAIE_HOME": str(home)}
                for source in ("startup", "resume"):
                    event = {"hook_event_name": "SessionStart", "source": source, "cwd": os.getcwd()}
                    answer = automatic_hooks.context_from_event(event, environ=env)
                    check.assertTrue(answer["hookSpecificOutput"]["additionalContext"])
                plan = gaie_router.route("افحص سديد", environ=env)
                check.assertEqual((plan["status"], plan["intent"]), ("routed", "audit"))
                check.assertFalse(plan["write_allowed"])
                with check.assertRaises(workspace_policy.WorkspacePolicyError):
                    workspace_policy.validate_workspace(folder, intent="build")
                with check.assertRaises(orchestration.CoordinationError):
                    orchestration.TaskStore(home)
                with check.assertRaises(orchestration.CoordinationError):
                    memory.MemoryStore(home)
                with check.assertRaises(gaie_memory.MemoryError_):
                    gaie_memory.Memory("biz-pulse-ar", environ=env).store()
                check.assertFalse(home.exists())
        """)

    @unittest.skipUnless(os.name == "posix", "Checks the reduced feature set on a POSIX runner with system Git")
    def test_plain_audit_without_fwalk_never_reports_execution(self):
        self.isolated("""
            import os, subprocess, sys, tempfile, unittest
            from pathlib import Path
            sys.path.insert(0, str(Path.cwd()))
            sys.modules.update(dict.fromkeys(("fcntl", "pwd", "resource")))
            from engineering_os import automatic
            check = unittest.TestCase()
            with tempfile.TemporaryDirectory() as folder:
                repo = Path(folder) / "repo"
                env = {"GAIE_HOME": str(Path(folder) / "private"), "GAIE_AUTOMATIC_RECORD": "1"}
                subprocess.run(["git", "init", "-q", str(repo)], check=True)
                subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                                "https://github.com/faisaljohaimy-ship-it/biz-pulse-ar"], check=True)
                if hasattr(os, "fwalk"):
                    del os.fwalk
                for prompt in ("افحص سديد", "audit Sadeed"):
                    result = automatic.classify(prompt, repo, environ=env)
                    check.assertEqual(result["intent"], "audit")
                    check.assertIn("WSL", result["context"])
                    check.assertIn("gaie-audit", result["context"])
                    check.assertEqual(result["skill"], "gaie-audit")
                    check.assertNotIn("evidence", result)
                check.assertFalse(Path(env["GAIE_HOME"]).exists())
        """)
