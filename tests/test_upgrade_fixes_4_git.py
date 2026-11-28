"""Re-check 3 of the target's Git remotes (recheck-upgrade-3 N4, pre-existing).

A FIFO at .git/config or .git/HEAD of the target made ``git remote -v`` block, and after workspace_policy's 10 s
timeout an uncaught ``subprocess.TimeoutExpired`` left ``upgrade`` in audit and upgrade mode. Before Git runs, the
engine now refuses a .git entry, or a first file Git reads of the repository it would use (HEAD, commondir, config,
config.worktree, in the Git directory and in its common directory), that is not a regular file; Git that still gives
no answer in time (here: an include of the config that names a FIFO) is an ``UpgradeError`` too.
"""

import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from engineering_os import upgrade_engine as engine, workspace_policy
from engineering_os.upgrade_engine import UpgradeError, upgrade

try:  # SEC-07: explicit process-only opt-in where the full sandbox tier is missing (tests/_target_code_mode.py)
    from tests._target_code_mode import opt_in_without_full_tier as setUpModule
except ImportError:
    try:  # imported from the tests directory (discover -s tests)
        from _target_code_mode import opt_in_without_full_tier as setUpModule
    except ImportError:  # a tree before SEC-07
        pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "upgrade" / "taskapp"
NOW = 1_800_000_000
GIT = shutil.which("git")
AUDIT, UPGRADE = "Audit the task management system", "Upgrade the task management system"


@unittest.skipUnless(GIT and hasattr(os, "mkfifo"), "needs git and FIFOs")
class GitFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gaie-f4g-", dir="/tmp")
        self.base = pathlib.Path(self.tmp.name)
        (self.base / "home").mkdir(mode=0o700)
        self.target = self.base / "target"
        shutil.copytree(FIXTURE, self.target)
        subprocess.run([GIT, "init", "-q", str(self.target)], check=True, capture_output=True,
                       env={"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})

    def tearDown(self):
        self.tmp.cleanup()

    def fifo(self, path):
        if path.exists():
            path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        os.mkfifo(path)

    def run_engine(self, command, name):
        return upgrade(self.target, command=command, workdir=self.base / name, now=NOW, environ={"GAIE_HOME": str(self.base / "home")})

    def assert_refused(self, entry, text="is not a regular file"):
        for number, command in enumerate((AUDIT, UPGRADE)):
            with self.subTest(command=command):
                with self.assertRaises(UpgradeError) as caught:  # at once: Git never ran, so nothing blocked
                    self.run_engine(command, f"wd-{number}")
                self.assertIn(f"{entry} {text}", str(caught.exception))
                self.assertFalse((self.base / f"wd-{number}").exists())

    def test_a_fifo_at_the_config_or_head_is_refused_before_git_runs(self):
        for name in ("config", "HEAD"):
            with self.subTest(name):
                original = (self.target / ".git" / name).read_bytes()
                self.fifo(self.target / ".git" / name)
                self.assert_refused(self.target / ".git" / name)
                (self.target / ".git" / name).unlink()
                (self.target / ".git" / name).write_bytes(original)

    def test_a_fifo_as_the_git_entry_on_the_way_to_the_repository_is_refused(self):
        repository = self.base / "repository"  # Git looks for .git in every directory up to it: a FIFO there blocks it
        (repository / "sub").mkdir(parents=True)
        shutil.move(str(self.target / ".git"), str(repository / ".git"))
        self.target = pathlib.Path(shutil.move(str(self.target), str(repository / "sub" / "target")))
        self.fifo(repository / "sub" / ".git")
        self.assert_refused(repository / "sub" / ".git", "is neither a directory nor a regular file")

    def test_a_fifo_in_the_common_directory_of_a_linked_checkout_is_refused(self):
        shutil.rmtree(self.target / ".git")
        subprocess.run([GIT, "init", "-q", "--bare", str(self.base / "meta")], check=True, capture_output=True,
                       env={"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
        worktree = self.base / "meta" / "worktrees" / "target"
        worktree.mkdir(parents=True)
        (worktree / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (worktree / "commondir").write_text("../..\n", encoding="utf-8")
        (self.target / ".git").write_text(f"gitdir: {worktree}\n", encoding="utf-8")
        self.fifo(self.base / "meta" / "config")
        self.assert_refused(self.base / "meta" / "config")

    def test_git_that_gives_no_answer_is_an_upgrade_error(self):
        self.fifo(self.base / "outside.fifo")  # an include the pre-check does not follow: Git blocks reading it
        with open(self.target / ".git" / "config", "a", encoding="utf-8") as stream:
            stream.write(f"[include]\n\tpath = {self.base / 'outside.fifo'}\n")
        run = subprocess.run

        def quick(*args, **kwargs):  # workspace_policy waits 10 s; 1 s gives the same outcome sooner
            kwargs["timeout"] = min(kwargs.get("timeout") or 1, 1)
            return run(*args, **kwargs)

        with mock.patch.object(workspace_policy.subprocess, "run", quick):
            with self.assertRaises(UpgradeError) as caught:
                self.run_engine(AUDIT, "wd-timeout")
        self.assertIn("Git gave no answer in time", str(caught.exception))
        with mock.patch.object(workspace_policy, "_git", side_effect=subprocess.TimeoutExpired(["git"], 10)):
            with self.assertRaises(UpgradeError):
                engine._registered_origin(self.target, {"GAIE_HOME": str(self.base / "home")})

    def test_a_fifo_git_never_reads_first_and_a_plain_repository_still_audit(self):
        self.assertEqual(self.run_engine(AUDIT, "wd-plain")["status"], "audited")
        self.fifo(self.target / ".git" / "hooks" / "p.fifo")
        self.assertEqual(self.run_engine(AUDIT, "wd-hooks")["status"], "audited")


if __name__ == "__main__":
    unittest.main()
