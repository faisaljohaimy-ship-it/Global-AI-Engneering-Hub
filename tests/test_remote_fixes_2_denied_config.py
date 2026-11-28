"""recheck-remote NEW-3: a remote with an empty or absent name may not carry promisor or program settings.

workspace_policy.DENIED_CONFIG matched remote\\..+\\.(promisor|partialclonefilter|uploadpack|receivepack|vcs), so
it needed a remote name of at least one character. Git 2.43 also reads `[remote ""]` (remote..promisor,
remote..uploadpack) and `[remote] promisor` (remote.promisor), and validate_workspace granted a write scope to such
a worktree although the policy refuses partial-clone settings and remote programs. Not exploitable on its own
today (the url.<x>.insteadOf an empty remote needs is refused by the same pattern), but the policy now matches an
empty or absent name. SYNTHETIC local repositories in a temporary directory; no network.
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, validate_workspace  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
REFUSED = "remote programs, partial-clone"
# The parent's pattern for the remote section: a remote name of at least one character.
NAMED_ONLY = re.compile(workspace_policy.DENIED_CONFIG.pattern.replace(r"remote\.(?:.*\.)?(", r"remote\..+\.("),
                        re.DOTALL)


def git(path, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
               GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
               GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid")
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True, env=env).stdout


class EmptyRemoteNameKeys(unittest.TestCase):
    def test_an_empty_or_absent_remote_name_is_denied(self):
        for key in ("remote..promisor", "remote.promisor", "remote..uploadpack", "remote..receivepack", "remote..vcs",
                    "remote..partialclonefilter", "remote.uploadpack", "remote.p.promisor", "remote.a.b.uploadpack",
                    "remote.x\ny.promisor"):
            with self.subTest(key=key):
                self.assertTrue(workspace_policy.DENIED_CONFIG.fullmatch(key))
        for key in ("remote..promisor", "remote.promisor", "remote..uploadpack"):
            with self.subTest(parent=key):
                self.assertIsNone(NAMED_ONLY.fullmatch(key), "premise: the parent pattern let it through")

    def test_ordinary_remote_settings_are_not_denied(self):
        for key in ("remote.origin.url", "remote.origin.fetch", "remote..url", "remote.promisor.url",
                    "remote.uploadpack.fetch", "remote.pushdefault", "remotes.x.promisor", "remote.x.promisorx",
                    "branch.main.remote"):
            with self.subTest(key=key):
                self.assertIsNone(workspace_policy.DENIED_CONFIG.fullmatch(key))


class EmptyRemoteNameWorktree(unittest.TestCase):
    """The reviewer's PoC empty_remote_write_scope.py: the common config names a nameless promisor remote."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2d-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.count = 0

    def worktree(self, common="", worktree_config=""):
        self.count += 1
        source = self.base / f"s{self.count}"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("x = 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        work = self.base / f"w{self.count}"
        branch = f"codex/gaie-upgrade-rf2d{self.count}"
        git(source, "worktree", "add", "-qb", branch, str(work))
        work.chmod(0o700)
        if worktree_config:
            git(source, "config", "extensions.worktreeConfig", "true")
            metadata = source / ".git/worktrees" / work.name
            (metadata / "config.worktree").write_text(worktree_config)
        with open(source / ".git/config", "a") as config:
            config.write(common)
        return work

    def grant(self, work):
        return validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")

    def test_a_nameless_promisor_or_program_remote_gets_no_write_scope(self):
        program = self.base / "planted.sh"
        cases = {
            '[remote ""] url, promisor, uploadpack': (f'[remote ""]\n\turl = {self.base}\n\tpromisor = true\n'
                                                      f"\tuploadpack = {program}\n", ""),
            "[remote] promisor": ("[remote]\n\tpromisor = true\n", ""),
            '[remote] promisor with a [remote ""] program': (f'[remote]\n\tpromisor = true\n[remote ""]\n\turl = {self.base}\n'
                                                             f"\tuploadpack = {program}\n", ""),
            '[remote ""] receivepack': (f'[remote ""]\n\treceivepack = {program}\n', ""),
            '[remote ""] promisor in config.worktree': ("", '[remote ""]\n\tpromisor = true\n'),
        }
        for label, (common, worktree_config) in cases.items():
            with self.subTest(form=label):
                work = self.worktree(common, worktree_config)
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                    self.grant(work)
        control = self.worktree()
        self.assertEqual(self.grant(control).checkout, control)

    def test_the_parent_pattern_granted_the_nameless_remote(self):
        """Premise: with the named-only pattern the reviewer's [remote ""] and [remote] worktrees got a write scope.

        The NOTE-1 check (any remote other than origin must be the registered repository) also refuses the [remote ""]
        URL; it is switched off here so that the config pattern alone is measured."""
        for common in (f'[remote ""]\n\turl = {self.base}\n\tpromisor = true\n', "[remote]\n\tpromisor = true\n"):
            work = self.worktree(common)
            with self.subTest(common=common), mock.patch.object(workspace_policy, "DENIED_CONFIG", NAMED_ONLY), \
                    mock.patch.object(workspace_policy, "_push_targets_are_origin", lambda path, common, expected: None):
                self.assertEqual(self.grant(work).checkout, work)
            with self.subTest(common=common, layer="NOTE-1 alone"), \
                    mock.patch.object(workspace_policy, "DENIED_CONFIG", NAMED_ONLY):
                if "url" in common:
                    with self.assertRaisesRegex(WorkspacePolicyError, "must be the registered repository"):
                        self.grant(work)


if __name__ == "__main__":
    unittest.main()
