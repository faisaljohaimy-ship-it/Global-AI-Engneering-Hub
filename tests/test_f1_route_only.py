"""F1 route-only test mode for Claude Code: separate, opt-in and deterministic (no model)."""

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
MODE = ROOT / ".claude/f1-route-only"
SETTINGS = MODE / "settings.json"
PRIVATE_MARKER = "f1-route-only-private-marker-5c1e"
DEFAULT_CONFIG = (
    ".claude/settings.json", "CLAUDE.md", "AGENTS.md", ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json", "plugins/gaie-universal/hooks/hooks.json",
)
# The tool calls an unrestricted session made after the Arabic read-only audit request
# «افحص سديد للقراءة فقط» at revision a42266a, plus an MCP documentation lookup and a web fetch.
OBSERVED_TOOL_CALLS = (
    ("Bash", {"command": 'python3 hub.py route "افحص سديد للقراءة فقط"'}),
    ("Skill", {"skill": "gaie-audit"}),
    ("mcp__claude-code-remote__add_repo", {"owner": "faisaljohaimy-ship-it", "repo": "biz-pulse-ar", "access": "read"}),
    ("Bash", {"command": "git clone --depth 1 https://github.com/faisaljohaimy-ship-it/biz-pulse-ar"}),
    ("Agent", {"subagent_type": "gaie-verifier", "prompt": "GAIE AUDIT (read-only)"}),
    ("Glob", {"pattern": "**/.env*"}),
    ("Read", {"file_path": "package.json"}),
    ("Grep", {"pattern": "service_role"}),
    ("mcp__library_docs__lookup", {"library": "next.js", "topic": "routing"}),
    ("WebFetch", {"url": "https://example.com/"}),
)


def _frontmatter(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    fields = {}
    for line in lines[1:lines.index("---", 1)]:
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


class RouteOnlyModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="f1-route-only-test-"))
        self.home = self.tmp / "gaie"
        self.settings = json.loads(SETTINGS.read_text(encoding="utf-8"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def command(self, event_name):
        groups = self.settings["hooks"][event_name]
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["hooks"]), 1)
        return groups[0]["hooks"][0]["command"]

    def run_hook(self, event_name, payload, **overrides):
        """Run the registered hook command exactly as the host does: through the shell."""
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.tmp),
               "GAIE_HOME": str(self.home), "CLAUDE_PROJECT_DIR": str(ROOT)}
        env.update(overrides)
        env = {key: value for key, value in env.items() if value is not None}
        data = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return subprocess.run(["sh", "-c", self.command(event_name)], input=data, env=env, cwd=ROOT,
                              capture_output=True, text=True, timeout=60)

    def prompt(self, text, **overrides):
        return self.run_hook("UserPromptSubmit", {
            "hook_event_name": "UserPromptSubmit", "session_id": "unit-test", "cwd": str(ROOT), "prompt": text,
        }, **overrides)

    def receipts(self):
        directory = self.home / "f1-route-only"
        return sorted(directory.glob("*.json")) if directory.is_dir() else []

    def blocked_receipt(self, text):
        run = self.prompt(text)
        self.assertEqual(run.returncode, 0, run.stderr)
        output = json.loads(run.stdout)
        self.assertEqual(output["decision"], "block")
        self.assertIs(output["continue"], False)
        self.assertEqual(output["reason"], output["stopReason"])
        [path] = self.receipts()
        return output, json.loads(path.read_text(encoding="utf-8")), path

    def test_mode_is_opt_in_and_default_configuration_is_untouched(self):
        self.assertNotIn(SETTINGS.relative_to(ROOT).as_posix(), (".claude/settings.json", ".claude/settings.local.json"))
        for relative in DEFAULT_CONFIG:
            path = ROOT / relative
            if path.is_file():
                self.assertNotIn("f1-route-only", path.read_text(encoding="utf-8"), relative)

    def test_normal_audit_still_runs_in_the_independent_verifier(self):
        fields = _frontmatter(ROOT / ".claude/skills/gaie-audit/SKILL.md")
        self.assertEqual((fields.get("context"), fields.get("agent")), ("fork", "gaie-verifier"))
        self.assertTrue((ROOT / ".claude/agents/gaie-verifier.md").is_file())

    def test_settings_register_two_fail_closed_hooks(self):
        self.assertEqual(sorted(self.settings), ["hooks"])
        self.assertEqual(sorted(self.settings["hooks"]), ["PreToolUse", "UserPromptSubmit"])
        self.assertEqual(self.settings["hooks"]["PreToolUse"][0]["matcher"], "*")
        for event_name, mode in (("UserPromptSubmit", "prompt"), ("PreToolUse", "tool")):
            command = self.command(event_name)
            self.assertIn('"$CLAUDE_PROJECT_DIR/.claude/f1-route-only/hook.py"', command)
            self.assertTrue(command.endswith(f" {mode} || exit 2"), command)

    def test_arabic_audit_request_is_routed_recorded_and_stopped(self):
        text = "افحص سديد للقراءة فقط"
        output, receipt, path = self.blocked_receipt(text)
        self.assertIn("skill gaie-audit", output["reason"])
        self.assertIn("gaie-verifier subagent", output["reason"])
        self.assertEqual(receipt["route"], {"classification": "engineering", "status": "routed", "intent": "audit",
                                            "engine": "AUDIT", "skill": "gaie-audit", "project": "biz-pulse-ar",
                                            "blockers": 0})
        skill_file = ROOT / ".claude/skills/gaie-audit/SKILL.md"
        self.assertEqual(receipt["skill"]["claude_host"]["sha256"], hashlib.sha256(skill_file.read_bytes()).hexdigest())
        self.assertEqual(receipt["skill"]["normal_mode_runs_in_agent"], "gaie-verifier")
        self.assertEqual(receipt["prompt_sha256"], hashlib.sha256(text.encode("utf-8")).hexdigest())
        self.assertEqual((receipt["mode"], receipt["action"], receipt["session"]), ("route-only", "block-prompt", "unit-test"))
        self.assertEqual(set(receipt["mode_permits"].values()), {False})
        body = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
        canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.assertEqual(receipt["receipt_sha256"], hashlib.sha256(canonical.encode("utf-8")).hexdigest())
        self.assertIn(receipt["receipt_sha256"][:12], output["reason"])
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
        if head.returncode == 0:
            self.assertEqual(receipt["hub_revision"], head.stdout.strip())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_english_engineering_request_selects_one_skill(self):
        output, receipt, _ = self.blocked_receipt("upgrade Sadeed")
        self.assertEqual((receipt["route"]["skill"], receipt["route"]["engine"]), ("gaie-upgrade", "MASTER_UPGRADE"))
        self.assertEqual(receipt["skill"]["name"], "gaie-upgrade")
        self.assertIn("skill gaie-upgrade", output["reason"])

    def test_ordinary_question_selects_no_skill_and_is_still_stopped(self):
        output, receipt, _ = self.blocked_receipt("What is the capital of France?")
        self.assertEqual(receipt["route"]["classification"], "ordinary")
        self.assertIsNone(receipt["route"]["skill"])
        self.assertIsNone(receipt["skill"])
        self.assertIn("no skill selected", output["reason"])

    def test_prompt_text_never_leaves_the_hook(self):
        for text in (f"What does {PRIVATE_MARKER} mean?", f"audit {PRIVATE_MARKER}", "x" * 2001):
            with self.subTest(chars=len(text)):
                run = self.prompt(text)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout)["decision"], "block")
                self.assertNotIn(PRIVATE_MARKER, run.stdout + run.stderr)
        self.assertEqual(len(self.receipts()), 3)
        for path in self.receipts():
            self.assertNotIn(PRIVATE_MARKER, path.read_text(encoding="utf-8"))
            self.assertNotIn("x" * 50, path.read_text(encoding="utf-8"))

    def test_every_observed_tool_call_is_refused(self):
        for tool, tool_input in OBSERVED_TOOL_CALLS:
            with self.subTest(tool=tool):
                run = self.run_hook("PreToolUse", {"hook_event_name": "PreToolUse", "session_id": "unit-test",
                                                   "tool_name": tool, "tool_input": tool_input})
                self.assertEqual(run.returncode, 0, run.stderr)
                decision = json.loads(run.stdout)["hookSpecificOutput"]
                self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        run = self.run_hook("PreToolUse", "{malformed")
        self.assertEqual(json.loads(run.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_failures_still_stop_the_prompt(self):
        cases = {
            "malformed event": ("{malformed", {}),
            "missing project directory": (None, {"CLAUDE_PROJECT_DIR": None}),
            "private home inside Git": (None, {"GAIE_HOME": str(ROOT / ".claude/f1-route-only")}),
        }
        for name, (payload, overrides) in cases.items():
            with self.subTest(case=name):
                if payload is None:
                    payload = {"hook_event_name": "UserPromptSubmit", "prompt": f"audit {PRIVATE_MARKER}"}
                run = self.run_hook("UserPromptSubmit", payload, **overrides)
                self.assertEqual(run.returncode, 2, run.stdout)
                self.assertNotIn(PRIVATE_MARKER, run.stdout + run.stderr)
        self.assertEqual(self.receipts(), [])
        self.assertEqual(list((ROOT / ".claude/f1-route-only").glob("*.json")), [SETTINGS])

    def test_shared_receipt_directory_is_refused(self):
        (self.home / "f1-route-only").mkdir(parents=True)
        (self.home / "f1-route-only").chmod(0o755)
        run = self.prompt("upgrade Sadeed")
        self.assertEqual(run.returncode, 2)
        self.assertEqual(self.receipts(), [])


if __name__ == "__main__":
    unittest.main()
