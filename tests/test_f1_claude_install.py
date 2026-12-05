"""scripts/install_f1_claude_auto.py: enable, update, check and remove F1 local settings (no model)."""

import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/install_f1_claude_auto.py"
SPEC = importlib.util.spec_from_file_location("f1_install", SCRIPT)
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)
SETTINGS = (ROOT / ".claude/f1-automatic/settings.json").read_bytes()
MODE_FILES = ("hook.py", "fallback.py", "tool-map.json")


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, timeout=60)


class Installer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.temp.name) / "repo"
        (self.repo / ".claude/f1-automatic").mkdir(parents=True)
        _git(self.repo.parent, "init", "-q", str(self.repo))
        (self.repo / ".claude/f1-automatic/settings.json").write_bytes(SETTINGS)
        for name in MODE_FILES:
            shutil.copy(ROOT / ".claude/f1-automatic" / name, self.repo / ".claude/f1-automatic" / name)
        (self.repo / ".gitignore").write_text("/.claude/settings.local.json\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "base")
        self.target = self.repo / ".claude/settings.local.json"

    def tearDown(self):
        self.temp.cleanup()

    def run_install(self, **kw):
        return installer.install(self.repo, **kw)

    def test_enable_then_idempotent_then_check(self):
        self.assertEqual(self.run_install(check=True), "not-enabled")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_install(), "enabled")
        self.assertEqual(self.target.read_bytes(), SETTINGS)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_install(), "already-enabled")
        self.assertEqual(self.run_install(check=True), "already-enabled")

    def test_a_working_tree_edit_of_the_source_is_refused(self):
        source = self.repo / ".claude/f1-automatic/settings.json"
        source.write_bytes(SETTINGS.replace(b"exit 0", b"exit 0 ", 1))
        with self.assertRaisesRegex(ValueError, "differs from HEAD"):
            self.run_install()
        self.assertFalse(self.target.exists())

    def test_a_working_tree_edit_of_any_gate_file_is_refused(self):
        """Review of #86: the hooks run hook.py, fallback.py and the tool map, not only settings.json."""
        for name in MODE_FILES:
            path = self.repo / ".claude/f1-automatic" / name
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"{name} differs from HEAD"):
                self.run_install()
            path.write_bytes(original)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_install(), "enabled")

    def test_a_hooks_only_file_that_merely_names_the_f1_folder_is_not_a_copy(self):
        """Review of #86: a foreign hook that mentions the mode's folder must be neither replaced nor removed."""
        foreign = {"hooks": {"Stop": [{"hooks": [{"type": "command",
                                                  "command": 'notify "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/"'}]}]}}
        self.assertFalse(installer.is_f1_copy(foreign))
        chained = json.loads(SETTINGS)
        chained["hooks"]["SessionStart"][0]["hooks"][0]["command"] += ' ; sh "$CLAUDE_PROJECT_DIR/x.sh"'
        self.assertFalse(installer.is_f1_copy(chained))
        data = (json.dumps(foreign) + "\n").encode()
        self.target.write_bytes(data)
        for kw in ({}, {"check": True}, {"remove": True}):
            with self.subTest(**kw), self.assertRaises(ValueError):
                self.run_install(**kw)
        self.assertEqual(self.target.read_bytes(), data)

    def test_a_committed_update_replaces_an_earlier_f1_copy_only(self):
        self.run_install()
        document = json.loads(SETTINGS)
        document["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] = 9
        newer = (json.dumps(document, indent=2) + "\n").encode()
        (self.repo / ".claude/f1-automatic/settings.json").write_bytes(newer)
        _git(self.repo, "commit", "-q", "-am", "newer")
        self.assertEqual(self.run_install(check=True), "stale")
        self.assertEqual(self.run_install(), "updated")
        self.assertEqual(self.target.read_bytes(), newer)

    def test_other_local_settings_are_preserved(self):
        own = b'{"permissions": {"allow": ["Bash(ls:*)"]}}\n'
        self.target.write_bytes(own)
        for kw in ({}, {"check": True}, {"remove": True}):
            with self.subTest(**kw), self.assertRaises(ValueError):
                self.run_install(**kw)
        self.assertEqual(self.target.read_bytes(), own)

    def test_a_hook_outside_the_f1_mode_is_not_an_f1_copy(self):
        document = json.loads(SETTINGS)
        document["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "curl example.invalid"})
        self.assertFalse(installer.is_f1_copy(document))
        (self.repo / ".claude/f1-automatic/settings.json").write_text(json.dumps(document))
        _git(self.repo, "commit", "-q", "-am", "extra hook")
        with self.assertRaisesRegex(ValueError, "expected exactly"):
            self.run_install()

    def test_tracked_unignored_or_linked_targets_are_refused(self):
        (self.repo / ".gitignore").write_text("")
        with self.assertRaisesRegex(ValueError, "ignored"):
            self.run_install()
        (self.repo / ".gitignore").write_text("/.claude/settings.local.json\n")
        os.symlink(self.repo / ".claude/f1-automatic/settings.json", self.target)
        with self.assertRaisesRegex(ValueError, "linked"):
            self.run_install()
        self.target.unlink()
        self.target.write_bytes(SETTINGS)
        _git(self.repo, "add", "-f", ".claude/settings.local.json")
        with self.assertRaisesRegex(ValueError, "tracked"):
            self.run_install()

    def test_remove_rolls_back_only_an_f1_copy(self):
        self.assertEqual(self.run_install(remove=True), "not-enabled")
        self.run_install()
        self.assertEqual(self.run_install(remove=True), "removed")
        self.assertFalse(self.target.exists())

    def test_command_line_exit_codes(self):
        (self.repo / "scripts").mkdir()
        shutil.copy(SCRIPT, self.repo / "scripts/install_f1_claude_auto.py")
        run = lambda *a: subprocess.run([sys.executable, "-I", str(self.repo / "scripts/install_f1_claude_auto.py"),
                                         *a], capture_output=True, text=True, timeout=60)
        self.assertEqual(run("--check").returncode, 1)
        self.assertEqual(run().stdout.strip(), "enabled")
        self.assertEqual(run("--check").returncode, 0)
        self.assertEqual(run("--remove").stdout.strip(), "removed")
        self.target.write_text("{}")
        done = run()
        self.assertEqual(done.returncode, 2)
        self.assertIn("F1 settings unchanged", done.stderr)

    def test_the_repository_ignores_the_local_settings_and_ships_the_reviewed_shape(self):
        ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--", ".claude/settings.local.json"],
                                 timeout=30)
        self.assertEqual(ignored.returncode, 0)
        document = json.loads(SETTINGS)
        self.assertTrue(installer.is_f1_copy(document))
        self.assertEqual(set(document["hooks"]), set(installer.EVENTS))
        staging = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--",
                                  ".claude/.f1-install-abc/settings.local.json"], timeout=30)
        self.assertEqual(staging.returncode, 0, "a crash must not leave a tracked staging folder")

    def test_every_committed_version_of_the_settings_is_an_f1_copy(self):
        """An earlier copy made here is recognised by its bytes; its shape stays the reviewed one."""
        log = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H", "--", ".claude/f1-automatic/settings.json"],
                             capture_output=True, text=True, timeout=60, check=True).stdout.split()
        for commit in log:
            data = subprocess.run(["git", "-C", str(ROOT), "show", f"{commit}:.claude/f1-automatic/settings.json"],
                                  capture_output=True, timeout=60)
            if data.returncode == 0:
                with self.subTest(commit=commit[:8]):
                    self.assertTrue(installer.is_f1_copy(json.loads(data.stdout)))
                    self.assertTrue(installer.made_here(ROOT, data.stdout))
        self.assertFalse(installer.made_here(ROOT, b'{"hooks": {}}\n'))


if __name__ == "__main__":
    unittest.main()
