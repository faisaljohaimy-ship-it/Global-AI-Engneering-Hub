"""The installed-mode probe: no `--settings`, and a skill counts only by what the first call did."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import probe_f1_claude_installed as probe  # noqa: E402

RECORD = ROOT / "docs/evidence/f1-claude-installed.json"
SKILL_TEXT = "---\nname: security-review\ndescription: Review.\n---\n"


def valid_record():
    """A record with the whole schema the verdict reads, every fact as a passing run records it."""
    digest = "d" * 64
    return {"base_revision": "r" * 40,
            "sources": {f"{probe.live.MODE}/settings.json": digest, "scripts/probe_f1_claude_installed.py": "p" * 64},
            "install": {"no_f1_hook_before": True, "check_before": "not-enabled", "install_exit": 0,
                        "local_settings_equal_committed": True, "local_settings_sha256": digest,
                        "work_tree_clean_after_install": True, "remove_exit": 0,
                        "local_settings_absent_after_remove": True},
            "control_before_install": {"f1_start_context_bytes": 0, "f1_prompt_context_bytes": 0,
                                       "transcript_sha256": "c" * 64,
                                       "checks": {name: True for name in probe.CONTROL_CHECKS}},
            "scenarios": {name: {"checks": {check: True for check in probe.SCENARIO_CHECKS},
                                 "transcript_sha256": "t" * 64, "shortlist": ["security-review"],
                                 "skill_used": {"skill": "security-review", "route": "shell-print"}}
                          for name in probe.SCENARIOS}}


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

    def test_the_verdict_accepts_the_full_schema(self):
        self.assertTrue(probe.passed(valid_record()))
        self.assertEqual(len(probe.CONTROL_CHECKS), 4)
        self.assertEqual(len(probe.SCENARIO_CHECKS), 10)

    def test_the_verdict_follows_every_install_fact(self):
        for key, value in (("no_f1_hook_before", False), ("no_f1_hook_before", 1), ("check_before", "already-enabled"),
                           ("install_exit", 1), ("install_exit", False), ("install_exit", None),
                           ("local_settings_equal_committed", "true"), ("local_settings_sha256", "e" * 64),
                           ("work_tree_clean_after_install", [True]), ("remove_exit", 2), ("remove_exit", False),
                           ("local_settings_absent_after_remove", 1)):
            record = valid_record()
            record["install"][key] = value
            self.assertFalse(probe.passed(record), (key, value))
            record = valid_record()
            del record["install"][key]
            self.assertFalse(probe.passed(record), key)

    def check_positions(self):
        yield "control", (lambda record: record["control_before_install"]), probe.CONTROL_CHECKS
        for name in probe.SCENARIOS:
            yield name, (lambda record, name=name: record["scenarios"][name]), probe.SCENARIO_CHECKS

    def test_the_verdict_needs_every_check_exactly_true_in_every_position(self):
        for where, row_of, names in self.check_positions():
            for bad in ({}, None, [], [True] * len(names), "checks", list(names)):
                record = valid_record()
                row_of(record)["checks"] = bad
                self.assertFalse(probe.passed(record), (where, bad))
            record = valid_record()
            del row_of(record)["checks"]
            self.assertFalse(probe.passed(record), (where, "no checks"))
            for name in names:
                record = valid_record()
                del row_of(record)["checks"][name]
                self.assertFalse(probe.passed(record), (where, name, "missing"))
                for value in (False, 1, "true", [True], None, 1.0):
                    record = valid_record()
                    row_of(record)["checks"][name] = value
                    self.assertFalse(probe.passed(record), (where, name, value))
            record = valid_record()
            row_of(record)["checks"]["extra"] = True
            self.assertFalse(probe.passed(record), (where, "extra"))

    def test_the_verdict_needs_both_scenarios_a_control_and_a_shortlisted_skill(self):
        for change in (lambda r: r.pop("scenarios"), lambda r: r.pop("control_before_install"),
                       lambda r: r.pop("install"), lambda r: r.pop("sources"),
                       lambda r: r["scenarios"].pop(probe.SCENARIOS[0]),
                       lambda r: r["scenarios"].update(extra=r["scenarios"][probe.SCENARIOS[0]]),
                       lambda r: r["scenarios"].update({probe.SCENARIOS[1]: None}),
                       lambda r: r["scenarios"][probe.SCENARIOS[0]].update(skill_used=None),
                       lambda r: r["scenarios"][probe.SCENARIOS[0]].update(skill_used=True),
                       lambda r: r["scenarios"][probe.SCENARIOS[0]].update(
                           skill_used={"skill": "release-engineering", "route": "skill-tool"}),
                       lambda r: r["scenarios"][probe.SCENARIOS[0]].update(
                           skill_used={"skill": "security-review", "route": "note"}),
                       lambda r: r["scenarios"][probe.SCENARIOS[1]].update(shortlist=[]),
                       lambda r: r["control_before_install"].update(f1_start_context_bytes=1435),
                       lambda r: r["control_before_install"].update(f1_prompt_context_bytes=False),
                       lambda r: r["control_before_install"].pop("f1_start_context_bytes")):
            record = valid_record()
            change(record)
            self.assertFalse(probe.passed(record))
        for bad in (None, [], "record", {}):
            self.assertFalse(probe.passed(bad))

    def control_row(self, events, exit_code=0):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "control.jsonl"
            path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
            return probe.control(path, {"exit": exit_code, "seconds": 1.0})

    def test_the_control_fails_on_each_of_its_own_facts(self):
        def hook(name, context):
            return {"type": "system", "subtype": "hook_response", "hook_name": name,
                    "output": json.dumps({"hookSpecificOutput": {"additionalContext": context}})}
        done = {"type": "result", "subtype": "success"}
        clean = self.control_row([done])
        self.assertIs(clean["passed"], True)
        self.assertEqual(clean["checks"], {name: True for name in probe.CONTROL_CHECKS})
        cases = {
            "no_f1_start_context": ([hook("SessionStart:startup", "F1 automatic mode is on."), done], 0),
            "no_f1_prompt_note": ([hook("UserPromptSubmit", "F1 shortlist from the local skill index"), done], 0),
            "session_completed": ([{"type": "result", "subtype": "error_max_turns"}], 0),
            "finished_in_time": ([done], None),
        }
        for name, (events, exit_code) in cases.items():
            with self.subTest(check=name):
                row = self.control_row(events, exit_code)
                self.assertIs(row["checks"][name], False)
                self.assertIs(row["passed"], False)
                self.assertEqual([key for key, value in row["checks"].items() if not value], [name])
                record = valid_record()
                record["control_before_install"] = row
                self.assertFalse(probe.passed(record))
        self.assertIs(self.control_row([])["checks"]["session_completed"], False)  # an empty transcript

    def test_the_control_session_runs_before_the_installer(self):
        calls = []

        class Stop(Exception):
            pass

        def fake_run(argv, **kwargs):
            argv = [str(word) for word in argv]
            if probe.INSTALLER in argv:
                calls.append("check" if "--check" in argv else "install")
                if "--check" not in argv:
                    raise Stop
            else:
                calls.append("git")
            return probe.subprocess.CompletedProcess(argv, 0, "not-enabled\n", "")

        def fake_timed(argv, repo, path, timeout):
            calls.append("session:" + ("settings" if "--settings" in argv else "plain"))
            path.write_text(json.dumps({"type": "result", "subtype": "success"}), encoding="utf-8")
            return {"exit": 0, "seconds": 0.1}

        real_run, real_timed = probe.subprocess.run, probe._timed
        probe.subprocess.run, probe._timed = fake_run, fake_timed
        try:
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(Stop):
                probe.run("claude", folder, "r" * 40)
        finally:
            probe.subprocess.run, probe._timed = real_run, real_timed
        self.assertEqual(calls, ["git", "git", "check", "session:plain", "install"])

    def test_saved_transcripts_are_judged_again_without_a_model(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            for name in ("control", *probe.SCENARIOS):
                (folder / f"{name}.jsonl").write_text(json.dumps({"type": "result"}), encoding="utf-8")
            result = probe.reevaluate(folder, valid_record())
        self.assertFalse(result["model_called"])
        self.assertFalse(result["same_transcripts"])  # not the recorded transcripts
        self.assertFalse(result["passed"])
        self.assertEqual(result["verifier_sha256"],
                         hashlib.sha256((ROOT / "scripts/probe_f1_claude_installed.py").read_bytes()).hexdigest())
        self.assertEqual(result["run_revision"], "r" * 40)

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

    def test_the_transcripts_folder_is_readable_by_its_owner_only(self):
        # Codex review of 4f978d5: transcripts hold the full stream, so the folder is 0700
        # whether this run creates it or finds it empty, whatever the umask.
        row = {"passed": True, "skill_used": None}
        record = {"scenarios": {"one": row}, "control_before_install": {"passed": True}, "passed": True}
        with tempfile.TemporaryDirectory() as base, mock.patch.object(probe, "_git", return_value=""), \
                mock.patch.object(probe, "run", return_value=record), contextlib.redirect_stdout(io.StringIO()):
            old = os.umask(0o022)
            self.addCleanup(os.umask, old)
            there = pathlib.Path(base) / "there"
            there.mkdir(mode=0o755)
            for folder in (there, pathlib.Path(base) / "new"):
                with self.subTest(folder=folder.name):
                    out = pathlib.Path(base) / (folder.name + ".json")
                    self.assertEqual(probe.main(["--claude", "claude", "--transcripts", str(folder), "--out", str(out),
                                                 "--confirm-model-use"]), 0)
                    self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)

    @unittest.skipUnless(RECORD.is_file(), "no installed-mode record in this checkout")
    def test_the_record_is_bound_to_the_run_sources_and_to_this_verifier(self):
        record = json.loads(RECORD.read_text(encoding="utf-8"))
        self.assertEqual(record["schema"], probe.SCHEMA)
        self.assertEqual(sorted(record["sources"]), sorted(probe.SOURCES))
        own = "scripts/probe_f1_claude_installed.py"
        current = {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in probe.SOURCES}
        for path, digest in record["sources"].items():
            if path != own:  # what the sessions ran with: the gate, the installer, the transcript reader
                self.assertEqual(current[path], digest, path)
        # This probe's own digest in `sources` is the version that made the run. If the verdict rules
        # changed since, the record must say that this version judged the saved transcripts again.
        again = record.get("reevaluation")
        if record["sources"][own] != current[own]:
            self.assertIsInstance(again, dict, "the probe changed after the run: re-evaluate the saved transcripts")
            self.assertEqual(again["verifier_sha256"], current[own])
        if again is not None:
            self.assertEqual(again["run_probe_sha256"], record["sources"][own])
            self.assertEqual(again["run_revision"], record["base_revision"])
            self.assertIs(again["model_called"], False)
            for key in ("same_transcripts", "same_checks", "same_skill_used", "passed"):
                self.assertIs(again[key], True, key)
        self.assertIs(record["passed"], True)
        self.assertTrue(probe.passed(record))  # recomputed from the recorded facts
        self.assertEqual(record["host"]["settings_argument"], "none")
        for name in probe.SCENARIOS:
            self.assertEqual(list(record["scenarios"][name]["checks"]), list(probe.SCENARIO_CHECKS))
        self.assertEqual(list(record["control_before_install"]["checks"]), list(probe.CONTROL_CHECKS))
        text = RECORD.read_text(encoding="utf-8")
        for private in ("/tmp/", "/home/", "/root/"):
            self.assertNotIn(private, text)

class PartialRecordTests(unittest.TestCase):
    """The cloud and interactive records are single observations: they must not read as a pass."""

    def test_the_partial_records_claim_no_pass_and_hold_no_private_path(self):
        for name in ("f1-claude-cloud.json", "f1-claude-interactive.json"):
            path = ROOT / "docs/evidence" / name
            if not path.is_file():
                continue
            with self.subTest(record=name):
                text = path.read_text(encoding="utf-8")
                record = json.loads(text)
                self.assertIsNone(record["passed"])
                self.assertNotIn("pass", record["verdict"].lower())
                self.assertTrue(record["not_shown"])
                for private in ("/tmp/", "/home/", "/root/"):
                    self.assertNotIn(private, text)


if __name__ == "__main__":
    unittest.main()
