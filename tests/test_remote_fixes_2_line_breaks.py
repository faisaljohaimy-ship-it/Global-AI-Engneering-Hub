"""recheck-remote-2 UR-3: a remote user or remote name that str.splitlines() breaks is not read as several lines.

str.splitlines() also ends a line at \\x0b, \\x0c, \\x1c-\\x1e, \\x85, U+2028 and U+2029. REMOTE accepted those characters in
the user info, and Git, libcurl and OpenSSH keep them in the user name and still contact github.com, so a line-based
reader of `git remote -v` saw no registered remote (the reviewer's PoC: upgrade_engine.route_command took the
registered project's own default-branch checkout for an explicit local target). workspace_policy._repo_id now refuses
a user part of any form with a C0 or C1 control character, U+2028 or U+2029, and workspace_policy splits Git's output
at \\n only (_lines). The second part closes a gap of this lane's NOTE-1 check, found while fixing UR-3: a second
remote named "origin<U+2028>origin" with another URL was read as two remotes named origin, skipped, and the write
scope was granted although `git push` to that name reaches the other URL.
upgrade_engine._registered_origin, owned by another lane, still splits `git remote -v` with str.splitlines(); the
one-line change there is requested (requests/remote-fixes-2.json) and not tested here.
SYNTHETIC local repositories in a temporary directory; no network (the only push goes to a local bare repository).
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
from engineering_os.workspace_policy import WorkspacePolicyError, _lines, _repo_id, validate_workspace  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
REFUSED = "Unicode line separator|split differently"  # C0 in a URL authority: the earlier rule
BREAKS = ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")


def forms(user):
    return {"https": f"https://{user}{AT}github.com/{SLUG}.git", "ssh": f"ssh://{user}{AT}github.com/{SLUG}.git",
            "git+ssh": f"git+ssh://{user}{AT}github.com/{SLUG}.git", "scp": f"{user}{AT}github.com:{SLUG}.git"}


# The four origins of the reviewer's PoC (e2e_url_identity.py part D).
POC_ORIGINS = (f"https://x\u2028{AT}github.com/{SLUG}.git", f"ssh://git\x85{AT}github.com/{SLUG}.git",
               f"git\x1c{AT}github.com:{SLUG}.git", f"git\u2029{AT}github.com:{SLUG}.git")


def env():
    values = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True, env=env(),
                          stdin=subprocess.DEVNULL, timeout=60).stdout


class LineBreakingUser(unittest.TestCase):
    def test_a_user_that_splitlines_breaks_is_refused_in_every_form(self):
        for char in BREAKS:
            for form, url in forms(f"git{char}x").items():
                with self.subTest(char=ascii(char), form=form):
                    self.assertGreater(len(url.splitlines()), 1, "premise: str.splitlines() breaks this remote")
                    with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                        _repo_id(url)

    def test_the_poc_origins_and_other_controls_are_refused(self):
        for url in (*POC_ORIGINS, f"https://git\x9f{AT}github.com/{SLUG}.git", f"git\x01{AT}github.com:{SLUG}.git"):
            with self.subTest(url=ascii(url)):
                self.assertTrue(workspace_policy.REMOTE.fullmatch(url), "premise: REMOTE alone still matches it")
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                    _repo_id(url)

    def test_other_non_ascii_users_keep_the_id(self):
        for url in (f"f\u00e4isal{AT}github.com:{SLUG}.git", f"https://\u00e9{AT}github.com/{SLUG}.git",
                    f"ssh://git\u00a0x{AT}github.com/{SLUG}.git"):
            with self.subTest(url=ascii(url)):
                self.assertEqual(_repo_id(url), SLUG)

    def test_git_output_is_split_at_newline_only(self):
        self.assertEqual(_lines(""), [])
        self.assertEqual(_lines("a\nb\n"), ["a", "b"])
        self.assertEqual(_lines("origin\norigin\u2028origin\n"), ["origin", "origin\u2028origin"])
        self.assertEqual("origin\norigin\u2028origin\n".splitlines(), ["origin", "origin", "origin"])


class LineBreakingRemoteName(unittest.TestCase):
    """A second remote whose name holds a line separator is checked like any other remote."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2l-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.count = 0

    def worktree(self, origin=f"https://github.com/{SLUG}.git", extra=None):
        self.count += 1
        source = self.base / f"s{self.count}"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("x = 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "config", "--", "remote.origin.url", origin)
        if extra:
            git(source, "config", "--", f"remote.{extra[0]}.url", extra[1])
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        work = self.base / f"w{self.count}"
        git(source, "worktree", "add", "-qb", f"codex/gaie-upgrade-rf2l{self.count}", str(work))
        work.chmod(0o700)
        return work

    def validate(self, work):
        return validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")

    def test_a_hidden_second_remote_is_refused_a_write_scope(self):
        mirror = self.base / "mirror.git"
        git(self.base, "init", "-q", "--bare", str(mirror))
        for char in ("\u2028", "\x85", "\x1c"):
            name = f"origin{char}origin"
            work = self.worktree(extra=(name, str(mirror)))
            with self.subTest(name=ascii(name)):
                self.assertEqual(git(work, "remote").split("\n")[:2], ["origin", name], "premise: Git lists the remote")
                with self.assertRaisesRegex(WorkspacePolicyError, "Every other remote"):
                    self.validate(work)
        git(work, "push", "-q", name, "HEAD:refs/heads/probe")
        self.assertTrue(git(mirror, "rev-parse", "--verify", "refs/heads/probe").strip(),
                        "premise: a push to that name reaches the other URL")
        same = self.worktree(extra=("mirror\u2028b", f"https://github.com/{SLUG}"))
        self.assertEqual(self.validate(same).checkout, same, "a second remote of the registered repository is still accepted")

    def test_a_line_breaking_origin_user_is_refused_for_its_user_not_its_line_count(self):
        work = self.worktree(origin=POC_ORIGINS[0])
        with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
            self.validate(work)
        control = self.worktree()
        self.assertEqual(self.validate(control).checkout, control)


if __name__ == "__main__":
    unittest.main()
