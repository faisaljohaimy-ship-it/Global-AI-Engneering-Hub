"""remote-fixes-3 item 1: a write worktree's config may not choose what a plain `git push` sends.

_push_targets_are_origin checked where a push goes (origin), not what it sends: remote.<x>.push, remote.<x>.mirror and
push.default were granted. With remote.origin.push=:refs/heads/main a plain `git push` from claude/x deleted main of
the registered repository; +HEAD:refs/heads/main overwrote it and remote.origin.mirror=true force-pushed every local
ref. These keys are now refused in the common config and in config.worktree, in any case, for any remote name, a URL
used as a name and the nameless forms (remote..push, [remote] push), and push.default is granted only as simple or
current (or unset). SYNTHETIC local repositories in a temporary directory; no network (the premise pushes go to a
local bare repository).
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, validate_workspace  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
REFUSED = "Push refspecs, mirror remotes and a push.default"


def env():
    values = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args, check=True):
    return subprocess.run(["git", "-C", str(path), *args], check=check, capture_output=True, text=True, env=env(),
                          stdin=subprocess.DEVNULL, timeout=60)


class Fixture(unittest.TestCase):
    prefix = "rf3p-"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=self.prefix, dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.count = 0

    def worktree(self, common="", worktree_config="", origin=f"https://github.com/{SLUG}.git"):
        """A linked claude/ worktree; `common` and `worktree_config` are appended to .git/config and config.worktree."""
        self.count += 1
        source = self.base / f"s{self.count}"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("x = 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "remote", "add", "origin", origin)
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        branch = f"claude/rf3-{self.count}"
        work = self.base / f"w{self.count}"
        git(source, "worktree", "add", "-qb", branch, str(work))
        work.chmod(0o700)
        if worktree_config:
            git(source, "config", "extensions.worktreeConfig", "true")
            (source / ".git/worktrees" / work.name / "config.worktree").write_text(worktree_config)
        with open(source / ".git/config", "a") as config:
            config.write(common)
        return work, branch

    def grant(self, work):
        return validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")


class PushConfig(Fixture):
    def test_push_refspecs_mirrors_and_push_defaults_are_refused(self):
        cases = {
            "origin push deletes main (PoC)": ('[remote "origin"]\n\tpush = :refs/heads/main\n', ""),
            "origin push overwrites main": ('[remote "origin"]\n\tpush = +HEAD:refs/heads/main\n', ""),
            "origin mirror": ('[remote "origin"]\n\tmirror = true\n', ""),
            "upper-case key": ('[REMOTE "origin"]\n\tPUSH = refs/heads/x:refs/heads/main\n', ""),
            "another remote's push": ('[remote "other"]\n\tpush = :refs/heads/main\n', ""),
            "URL as remote name": (f'[remote "https://github.com/{SLUG}.git"]\n\tpush = :refs/heads/main\n', ""),
            "nameless remote..push": ('[remote ""]\n\tpush = :refs/heads/main\n', ""),
            "[remote] push": ("[remote]\n\tpush = :refs/heads/main\n", ""),
            "[remote] mirror": ("[remote]\n\tmirror\n", ""),
            "push in config.worktree": ("", '[remote "origin"]\n\tpush = :refs/heads/main\n'),
            "mirror in config.worktree": ("", '[Remote "origin"]\n\tMirror = true\n'),
            "push.default matching": ("[push]\n\tdefault = matching\n", ""),
            "push.default upstream": ("[push]\n\tdefault = upstream\n", ""),
            "push.default tracking": ("[push]\n\tdefault = tracking\n", ""),
            "push.default nothing": ("[push]\n\tdefault = nothing\n", ""),
            "push.default without a value": ("[push]\n\tdefault\n", ""),
            "push.default in config.worktree": ("", "[PUSH]\n\tDefault = matching\n"),
        }
        for label, (common, worktree_config) in cases.items():
            with self.subTest(form=label):
                work, _ = self.worktree(common, worktree_config)
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                    self.grant(work)

    def test_simple_current_and_unset_push_defaults_keep_the_write_scope(self):
        for common in ("", "[push]\n\tdefault = simple\n", "[push]\n\tdefault = current\n",
                       "[push]\n\tautoSetupRemote = true\n\tfollowTags = false\n",
                       '[remote "origin"]\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'):
            with self.subTest(common=common):
                work, branch = self.worktree(common)
                self.assertEqual(self.grant(work).branch, branch)

    def test_names_and_the_previous_grant(self):
        for key in ("remote.origin.push", "remote.origin.mirror", "remote..push", "remote.push", "remote.mirror",
                    "remote.a.b.push", "remote.https://github.com/x.git.push"):
            with self.subTest(key=key):
                self.assertTrue(workspace_policy.PUSH_CONFIG.fullmatch(key))
                self.assertIsNone(workspace_policy.DENIED_CONFIG.fullmatch(key), "premise: the parent did not deny it")
        for key in ("remote.origin.pushurl", "remote.pushdefault", "remote.origin.mirrorx", "push.default"):
            with self.subTest(kept=key):
                self.assertIsNone(workspace_policy.PUSH_CONFIG.fullmatch(key))
        for value in ("simple", "current"):
            self.assertIsNone(workspace_policy._refused_config("push.default", value))
        for value in ("matching", "upstream", "tracking", "nothing", None, "Simple"):
            self.assertIsNotNone(workspace_policy._refused_config("push.default", value))


class PushPremise(Fixture):
    prefix = "rf3q-"

    def test_a_plain_push_with_a_push_refspec_deletes_main(self):
        """Premise: Git follows remote.origin.push on a plain `git push` from the agent's branch."""
        bare = self.base / "registered.git"
        git(self.base, "init", "-q", "--bare", "-b", "trunk", str(bare))  # local Git refuses to delete its HEAD branch
        for refspec, check in ((":refs/heads/main", lambda refs, head: "refs/heads/main" not in refs),
                               ("+HEAD:refs/heads/main", lambda refs, head: refs.get("refs/heads/main") == head)):
            with self.subTest(refspec=refspec):
                work, _ = self.worktree(origin=str(bare))
                git(work, "push", "-qf", "origin", "HEAD~0:refs/heads/main")
                (work / "app.py").write_text("x = 2\n")
                git(work, "commit", "-qam", "agent")
                git(work, "config", "remote.origin.push", refspec)
                git(work, "push", "-q")
                refs = dict(reversed(line.split()) for line in
                            git(bare, "for-each-ref", "--format=%(objectname) %(refname)").stdout.splitlines())
                self.assertTrue(check(refs, git(work, "rev-parse", "HEAD").stdout.strip()), refs)


if __name__ == "__main__":
    unittest.main()
