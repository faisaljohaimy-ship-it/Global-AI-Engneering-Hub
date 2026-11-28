"""recheck-remote NOTE-1: a write worktree's plain `git push` can only reach the registered repository.

validate_workspace checked only origin. A plain `git push` goes to branch.<b>.pushRemote, else remote.pushDefault,
else branch.<b>.remote, else origin, and each of those may name another remote or be a URL, so with the canonical
origin in place remote.pushDefault=mirror (or branch.<b>.pushRemote=mirror) still sent the push to
https://evil.example/x.git, and branch.<b>.remote=<URL> did the same (measured with a local bare repository).
validate_workspace now refuses a write scope when remote.pushDefault or any branch's pushRemote names anything but
origin, when any branch's remote names anything but origin or "." (the repository itself), and when any remote other
than origin has a fetch or push URL that is not the registered repository; a legacy .git/remotes or .git/branches
remote definition, which Git uses when a push names it but `git remote` does not list, is refused as well.
SYNTHETIC local repositories in a temporary directory; no network (the only push in this file goes to a local bare
repository).
"""
import os
import pathlib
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
EVIL = "https://evil.example/x.git"
REFUSED = "must name origin|must be the registered repository|legacy remote"


def env():
    values = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True, env=env(),
                          stdin=subprocess.DEVNULL).stdout


class PushTargets(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2p-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.count = 0

    def worktree(self, *settings, files=None):
        """A linked worktree with the canonical origin; `settings` are `git config` pairs, `{b}` is its branch."""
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
        branch = f"codex/gaie-upgrade-rf2p{self.count}"
        work = self.base / f"w{self.count}"
        git(source, "worktree", "add", "-qb", branch, str(work))
        work.chmod(0o700)
        for key, value in settings:
            git(source, "config", "--add", key.format(b=branch), value.format(b=branch, base=self.base))
        for name, text in (files or {}).items():
            (source / ".git" / name).parent.mkdir(parents=True, exist_ok=True)
            (source / ".git" / name).write_text(text)
        return work, branch

    def grant(self, work):
        return validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")

    def test_a_push_that_can_leave_the_registered_repository_is_refused(self):
        mirror = ("remote.mirror.url", EVIL)
        cases = {
            "remote.pushDefault names a second remote (PoC)": (mirror, ("remote.pushDefault", "mirror")),
            "branch pushRemote names a second remote (PoC)": (mirror, ("branch.{b}.pushRemote", "mirror")),
            "remote.pushDefault is a URL": (("remote.pushDefault", EVIL),),
            "branch pushRemote is a URL": (("branch.{b}.pushRemote", EVIL),),
            "branch remote is a URL": (("branch.{b}.remote", EVIL), ("branch.{b}.merge", "refs/heads/{b}")),
            "another branch's pushRemote": (("branch.main.pushRemote", EVIL),),
            "remote.pushDefault names a same-repository remote": (("remote.github.url", f"git{AT}github.com:{SLUG}.git"),
                                                                 ("remote.pushDefault", "github")),
            "a second remote with another URL": (mirror,),
            "a second remote with another push URL": (("remote.github.url", f"https://github.com/{SLUG}"),
                                                      ("remote.github.pushurl", EVIL)),
            "a second remote with a look-alike URL": (("remote.mirror.url", f"https://github.com.evil.example/{SLUG}"),),
            "remote.pushDefault with no value": (("remote.pushDefault", ""),),
        }
        for label, settings in cases.items():
            with self.subTest(form=label):
                work, _ = self.worktree(*settings)
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED) as caught:
                    self.grant(work)
                self.assertNotIn("evil", str(caught.exception), "the remote is never echoed")
        for name in ("remotes/mirror", "branches/mirror"):  # legacy remote definitions Git still reads
            with self.subTest(legacy=name):
                text = f"URL: {EVIL}\nPush: refs/heads/*:refs/heads/*\n" if name.startswith("remotes") else EVIL + "\n"
                work, _ = self.worktree(files={name: text})
                self.assertEqual(git(work, "remote", "get-url", "mirror").strip(), EVIL, "premise: Git reads it")
                self.assertNotIn("mirror", git(work, "remote").split(), "premise: `git remote` does not list it")
                with self.assertRaisesRegex(WorkspacePolicyError, "legacy remote"):
                    self.grant(work)

    def test_origin_and_same_repository_remotes_keep_the_write_scope(self):
        cases = {
            "the canonical worktree": (),
            "every push setting names origin": (("remote.pushDefault", "origin"), ("branch.{b}.pushRemote", "origin"),
                                                ("branch.{b}.remote", "origin"), ("branch.{b}.merge", "refs/heads/{b}")),
            "a branch that tracks the repository itself": (("branch.{b}.remote", "."), ("branch.{b}.merge", "refs/heads/main")),
            "a second remote for the same repository": (("remote.github.url", f"git{AT}github.com:{SLUG}.git"),
                                                        ("remote.github.pushurl", f"ssh://git{AT}github.com/{SLUG}")),
        }
        for label, settings in cases.items():
            with self.subTest(form=label):
                work, branch = self.worktree(*settings)
                scope = self.grant(work)
                self.assertEqual((scope.checkout, scope.branch), (work, branch))

    def test_without_the_check_a_plain_push_leaves_the_registered_repository(self):
        """Premise: origin alone was checked, and a plain `git push` follows branch.<b>.remote to another place."""
        other = self.base / "other.git"
        git(self.base, "init", "-q", "--bare", str(other))
        work, branch = self.worktree(("branch.{b}.remote", "{base}/other.git"), ("branch.{b}.merge", "refs/heads/{b}"))
        with mock.patch.object(workspace_policy, "_push_targets_are_origin", lambda path, common, expected: None):
            self.assertEqual(self.grant(work).checkout, work)
        with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
            self.grant(work)
        git(work, "push", "-q")
        self.assertIn(f"refs/heads/{branch}", git(other, "for-each-ref", "--format=%(refname)"),
                      "control: the plain push went to the branch's remote, not to origin")
        for settings in ((("remote.mirror.url", EVIL), ("remote.pushDefault", "mirror")),
                         (("remote.mirror.url", EVIL), ("branch.{b}.pushRemote", "mirror"))):
            work, _ = self.worktree(*settings)
            with self.subTest(settings=settings), \
                    mock.patch.object(workspace_policy, "_push_targets_are_origin", lambda path, common, expected: None):
                self.assertEqual(self.grant(work).checkout, work)


if __name__ == "__main__":
    unittest.main()
