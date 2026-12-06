"""The installed-mode probe: no `--settings`, and a skill counts only by what the first call did."""
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import probe_f1_claude_installed as probe  # noqa: E402

RECORD = ROOT / "docs/evidence/f1-claude-installed.json"
SKILL_TEXT = "---\nname: security-review\ndescription: Review.\n---\n"


def transcript(folder, name, data, result, *, is_error=False, parent=None):
    events = [
        {"type": "assistant", "parent_tool_use_id": parent,
         "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": data}]}},
        {"type": "user", "parent_tool_use_id": parent,
         "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": is_error,
                                  "content": [{"type": "text", "text": result}]}]}},
    ]
    path = pathlib.Path(folder) / "t.jsonl"
    path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
    return path


class InstalledProbe(unittest.TestCase):
    def use(self, name, data, result, shortlist=("security-review",), **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            return probe.skill_use(transcript(folder, name, data, result, **kwargs), list(shortlist), folder)

    def test_no_session_is_given_a_settings_argument(self):
        for name in (*probe.SCENARIOS, probe.CONTROL):
            argv = probe.session_argv("claude", name)
            flags = [word for word in argv if word.startswith("-")]
            self.assertEqual(flags, ["-p", "--output-format", "--verbose", "--include-hook-events",
                                     "--no-session-persistence", "--permission-mode", "--max-turns",
                                     "--max-budget-usd"])

    def test_the_skill_tool_counts_for_a_shortlisted_skill_only(self):
        self.assertEqual(self.use("Skill", {"skill": "security-review"}, "Launching skill"),
                         {"skill": "security-review", "route": "skill-tool"})
        self.assertIsNone(self.use("Skill", {"skill": "release-engineering"}, "Launching skill"))
        self.assertIsNone(self.use("Skill", {"skill": "security-review"}, "Unknown skill", is_error=True))

    def test_a_shell_print_counts_only_when_the_result_shows_the_skill(self):
        command = "cat skills/security-review/SKILL.md 2>/dev/null | head -60; echo ---; git ls-files"
        self.assertEqual(self.use("Bash", {"command": command}, SKILL_TEXT + "---\nfile\n"),
                         {"skill": "security-review", "route": "shell-print"})
        self.assertIsNone(self.use("Bash", {"command": command}, "---\nfile\n"))  # nothing was printed
        self.assertIsNone(self.use("Bash", {"command": command}, SKILL_TEXT, is_error=True))
        self.assertIsNone(self.use("Bash", {"command": "echo hi; " + command}, SKILL_TEXT))  # not first
        self.assertIsNone(self.use("Bash", {"command": "grep name skills/security-review/SKILL.md"}, SKILL_TEXT))
        self.assertIsNone(self.use("Bash", {"command": "cat skills/security-review/SKILL.md.bak"}, SKILL_TEXT))

    def test_a_read_counts_only_inside_the_clone_and_with_the_name_line(self):
        with tempfile.TemporaryDirectory() as folder:
            inside = str(pathlib.Path(folder) / "skills/security-review/SKILL.md")
            for text, expected in (("     1\u2192---\n     2\u2192name: security-review\n",
                                    {"skill": "security-review", "route": "read"}), ("File does not exist.", None)):
                path = transcript(folder, "Read", {"file_path": inside}, text)
                self.assertEqual(probe.skill_use(path, ["security-review"], folder), expected)
            path = transcript(folder, "Read", {"file_path": "/elsewhere/skills/security-review/SKILL.md"}, SKILL_TEXT)
            self.assertIsNone(probe.skill_use(path, ["security-review"], folder))

    def test_only_the_first_line_of_a_shell_command_is_read(self):
        self.assertIsNone(self.use("Bash", {"command": "cat README.md\ncat skills/security-review/SKILL.md"},
                                   SKILL_TEXT))
        self.assertIsNone(self.use("Bash", {"command": "cat skills/release-engineering/SKILL.md"},
                                   "name: release-engineering\n"))

    def test_the_verdict_follows_every_recorded_fact(self):
        good = {"sources": {f"{probe.live.MODE}/settings.json": "d"},
                "install": {"no_f1_hook_before": True, "check_before": "not-enabled", "install_exit": 0,
                            "local_settings_equal_committed": True, "local_settings_sha256": "d",
                            "work_tree_clean_after_install": True, "remove_exit": 0,
                            "local_settings_absent_after_remove": True},
                "control_before_install": {"checks": {"no_f1_start_context": True}},
                "scenarios": {name: {"checks": {"a": True}, "skill_used": {"skill": "s"}}
                              for name in probe.SCENARIOS}}
        self.assertTrue(probe.passed(good))
        for change in (("install", "no_f1_hook_before", False), ("install", "check_before", "already-enabled"),
                       ("install", "local_settings_sha256", "e"), ("install", "remove_exit", 2),
                       ("control_before_install", "checks", {"no_f1_start_context": False})):
            bad = json.loads(json.dumps(good))
            bad[change[0]][change[1]] = change[2]
            self.assertFalse(probe.passed(bad), change)
        bad = json.loads(json.dumps(good))
        bad["scenarios"][probe.SCENARIOS[0]]["skill_used"] = None
        self.assertFalse(probe.passed(bad))
        bad = json.loads(json.dumps(good))
        bad["scenarios"][probe.SCENARIOS[1]]["checks"]["a"] = False
        self.assertFalse(probe.passed(bad))

    def test_a_subagent_call_is_not_the_main_session_using_the_skill(self):
        self.assertIsNone(self.use("Skill", {"skill": "security-review"}, "Launching skill", parent="p1"))

    def test_a_session_with_no_tool_call_used_no_skill(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "t.jsonl"
            path.write_text(json.dumps({"type": "result"}), encoding="utf-8")
            self.assertIsNone(probe.skill_use(path, ["security-review"], folder))

    def test_f1_hooks_are_found_in_a_settings_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "settings.json"
            self.assertIsNone(probe.f1_hooks(path))
            path.write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"command": "swk-hook"}]}]}}))
            self.assertEqual(probe.f1_hooks(path), [])
            path.write_bytes((ROOT / probe.live.MODE / "settings.json").read_bytes())
            self.assertEqual(len(probe.f1_hooks(path)), 3)
            path.write_text("{")
            self.assertEqual(probe.f1_hooks(path), ["unreadable"])
        self.assertEqual(probe.f1_hooks(ROOT / ".claude/settings.json"), [])  # the frozen file carries none

    def test_a_run_needs_the_model_confirmation(self):
        with self.assertRaises(SystemExit):
            probe.main(["--claude", "claude", "--transcripts", tempfile.gettempdir(), "--out", "x.json"])

    @unittest.skipUnless(RECORD.is_file(), "no installed-mode record in this checkout")
    def test_the_record_is_bound_to_the_gate_and_installer_sources(self):
        record = json.loads(RECORD.read_text(encoding="utf-8"))
        self.assertEqual(record["schema"], probe.SCHEMA)
        self.assertEqual(sorted(record["sources"]), sorted(probe.SOURCES))
        for path, digest in record["sources"].items():
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), digest, path)
        self.assertTrue(record["passed"])
        self.assertTrue(probe.passed(record))  # recomputed from the recorded facts
        self.assertEqual(record["host"]["settings_argument"], "none")
        self.assertEqual(record["control_before_install"]["f1_start_context_bytes"], 0)
        for name in probe.SCENARIOS:
            self.assertTrue(record["scenarios"][name]["passed"], name)
            self.assertIn(record["scenarios"][name]["skill_used"]["skill"], record["scenarios"][name]["shortlist"])
        text = RECORD.read_text(encoding="utf-8")
        for private in ("/tmp/", "/home/", "/root/"):
            self.assertNotIn(private, text)


if __name__ == "__main__":
    unittest.main()
