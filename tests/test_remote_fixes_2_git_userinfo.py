"""recheck-remote-2 UR-2: a git:// remote with user info never names a registered project.

Git never strips the user info of a git:// URL: connect.c hands the whole "user@host" to getaddrinfo, or to
core.gitProxy as the host. workspace_policy._repo_id read github.com after the @, so
git://evil.example<at>github.com/<owner>/<repo> got the registered id, a write scope and the registered-project route
while Git resolved the name "evil.example<at>github.com". No public name of that form can be registered, so this is an
identity mismatch rather than a reachable attacker host; _repo_id now refuses any @ in a git:// authority.
SYNTHETIC local repositories in a temporary directory; no network. The host Git hands to the transport is measured
here with a logging core.gitProxy program that exits at once (the reviewer also measured getaddrinfo inside an
unshare -rn network namespace).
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

from engineering_os import upgrade_engine, workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, _repo_id, validate_workspace  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
E = "evil.example"
REFUSED = "user info of a git:// remote"
# The 5 FALSE-MATCH rows (family git-userinfo) of the reviewer's url_matrix2.py on cae7c8a, and two spellings more.
USER_INFO = {
    "git:// user git": f"git://git{AT}github.com/{SLUG}",
    "git:// user evil.example": f"git://{E}{AT}github.com/{SLUG}",
    "git:// user evil.example:9418": f"git://{E}:9418{AT}github.com/{SLUG}",
    "git:// user x, port 9418": f"git://x{AT}github.com:9418/{SLUG}",
    "git:// empty user": f"git://{AT}github.com/{SLUG}",
    "GIT:// in capitals": f"GIT://{E}{AT}github.com/{SLUG}",
    "git:// user and www.": f"git://{E}{AT}www.github.com/{SLUG}.git",
}


def env():
    values = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args, check=True):
    return subprocess.run(["git", "-C", str(path), *args], check=check, capture_output=True, text=True, env=env(),
                          stdin=subprocess.DEVNULL, timeout=60)


class GitProtocolUserInfo(unittest.TestCase):
    def test_user_info_in_a_git_url_is_refused(self):
        for label, url in USER_INFO.items():
            with self.subTest(form=label):
                self.assertTrue(workspace_policy.REMOTE.fullmatch(url), "premise: REMOTE alone still matches it")
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED) as caught:
                    _repo_id(url)
                self.assertNotIn(E, str(caught.exception), "the remote is never echoed")

    def test_a_git_url_without_user_info_and_other_schemes_with_one_keep_the_id(self):
        for url in (f"git://github.com/{SLUG}", f"git://github.com:9418/{SLUG}.git", f"https://git{AT}github.com/{SLUG}",
                    f"ssh://git{AT}github.com/{SLUG}.git", f"git{AT}github.com:{SLUG}.git"):
            with self.subTest(url=url):
                self.assertEqual(_repo_id(url), SLUG)


class GitProtocolUserInfoWorktree(unittest.TestCase):
    """The reviewer's PoC e2e_url_identity.py case A on a synthetic linked worktree."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2g-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.environ = {"GAIE_HOME": str(self.base / "gaie-home")}

    def worktree(self, origin):
        source = self.base / "s"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("x = 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "remote", "add", "origin", origin)
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        work = self.base / "w"
        git(source, "worktree", "add", "-qb", "codex/gaie-upgrade-rf2g", str(work))
        work.chmod(0o700)
        return work

    def test_git_resolves_the_user_info_with_the_host_and_the_worktree_is_refused(self):
        work = self.worktree(USER_INFO["git:// user evil.example"])
        log = self.base / "proxy.log"
        proxy = self.base / "proxy.sh"
        proxy.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\nexit 1\n")
        proxy.chmod(0o700)
        git(work, "-c", f"core.gitProxy={proxy}", "fetch", "origin", check=False)
        self.assertEqual(log.read_text().split("\n")[:2], [f"{E}{AT}github.com", "9418"],
                         "premise: Git hands the whole user@host to the transport")
        with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
            validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")
        with self.assertRaisesRegex(upgrade_engine.UpgradeError, "cannot be ruled out"):
            upgrade_engine.route_command("upgrade the system", environ=self.environ, workspace=str(work))


if __name__ == "__main__":
    unittest.main()
