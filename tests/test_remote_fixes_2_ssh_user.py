"""recheck-remote-2 UR-1: an ssh remote user that a Git-supported ssh client reads as another destination is refused.

Git hands "<user info>@<host>" of an ssh://, git+ssh://, ssh+git:// or scp-form remote to the ssh client unchanged, as
one argument. OpenSSH ends the user at the last @ and goes to github.com, but PuTTY plink, putty and TortoisePlink
(Git's plink variants) read a leading "telnet:" as a Telnet URL and "<protocol>," as a protocol prefix, and Dropbear's
dbclient reads "," as a list of hops and runs the earlier hops in a shell ProxyCommand. workspace_policy._repo_id read
github.com after the @, so ssh://telnet:evil.example:23<at>github.com/<owner>/<repo>.git got the registered id, a write
scope and the registered-project route while plink opened a Telnet session to evil.example:23. _repo_id now refuses
such a user part, and one with a shell metacharacter, a backslash, whitespace or a control character.
SYNTHETIC local repositories in a temporary directory; no network. The argv Git hands to the ssh client is measured
here with a logging program named plink that exits at once; what PuTTY and Dropbear do with that argument follows
their documented parsing (the reviewer's url_matrix2.py emulates it; no plink or dbclient binary is installed).
"""
import importlib.util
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


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


AUTHORITY_TESTS = _module("gaie_remote_fixes_2_ssh_user_authority", "tests/test_remote_fixes_2_repo_authority.py")
SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)  # remotes with user info are joined at run time: no e-mail- or credential-shaped literal here
E = "evil.example"
REFUSED = "PuTTY or Dropbear"
# The 6 FALSE-MATCH-plink and 5 FALSE-MATCH-dbclient rows of the reviewer's url_matrix2.py on cae7c8a.
CLIENT_REREAD = {
    "ssh telnet:evil:23 before github.com": f"ssh://telnet:{E}:23{AT}github.com/{SLUG}.git",
    "git+ssh telnet:evil:23": f"git+ssh://telnet:{E}:23{AT}github.com/{SLUG}.git",
    "ssh+git telnet:evil:23": f"ssh+git://telnet:{E}:23{AT}github.com/{SLUG}.git",
    "ssh telnet:evil (no port)": f"ssh://telnet:{E}{AT}github.com/{SLUG}.git",
    "ssh telnet:evil:2222 + :22": f"ssh://telnet:{E}:2222{AT}github.com:22/{SLUG}.git",
    "ssh.github.com telnet:": f"ssh://telnet:{E}:23{AT}ssh.github.com:443/{SLUG}.git",
    "ssh raw,x (same host)": f"ssh://raw,x{AT}github.com/{SLUG}.git",
    "ssh telnet,x (same host)": f"ssh://telnet,x{AT}github.com/{SLUG}.git",
    "scp raw,x (same host)": f"raw,x{AT}github.com:{SLUG}.git",
    "ssh dropbear multihop evil,git": f"ssh://{E},git{AT}github.com/{SLUG}.git",
    "ssh dropbear multihop shell": f"ssh://x$(touch${{IFS}}PWNED),git{AT}github.com/{SLUG}.git",
}
# Shell metacharacters, a backslash and control characters in an ssh user: refused although OpenSSH goes to github.com.
ALSO_REFUSED = {
    "ssh user ;": f"ssh://git;x{AT}github.com/{SLUG}.git",
    "ssh user $(..)": f"ssh://$(id){AT}github.com/{SLUG}.git",
    "scp user backtick": f"`id`{AT}github.com:{SLUG}.git",
    "scp user pipe": f"git|id{AT}github.com:{SLUG}.git",
    "scp user backslash": f"git\\x{AT}github.com:{SLUG}.git",
    "scp user control": f"git\x01{AT}github.com:{SLUG}.git",
    "scp user unit separator": f"git\x1f{AT}github.com:{SLUG}.git",
    "ssh telnet: in capitals": f"ssh://TELNET:{E}{AT}github.com/{SLUG}.git",
    "ssh user to another host": f"ssh://telnet:{E}{AT}gitlab.com/{SLUG}.git",
}
# ssh and https users that stay accepted: OpenSSH, PuTTY and libcurl contact github.com for them.
KEPT = {
    "ssh git:x": f"ssh://git:x{AT}github.com/{SLUG}.git",
    "ssh ssh: prefix": f"ssh://ssh:{AT}github.com/{SLUG}.git",
    "ssh empty user": f"ssh://{AT}github.com/{SLUG}.git",
    "scp non-ASCII user": f"fäisal{AT}github.com:{SLUG}.git",
    # "scp user a<at>b" moved to tests/test_remote_fixes_3_ssh_user.py: @ and ^ in a scp user are refused since
    # remote-fixes-3 item 3 (UR-1 parity with the URL form, whose second @ was already refused).
    "https login options (libcurl, not an ssh client)": f"https://u;AUTH=x{AT}github.com/{SLUG}.git",
    "https token user": f"https://x-access-token:t{AT}github.com/{SLUG}.git",
}


def env():
    values = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args, extra=None, check=True):
    return subprocess.run(["git", "-C", str(path), *args], check=check, capture_output=True, text=True,
                          env={**env(), **(extra or {})}, stdin=subprocess.DEVNULL, timeout=60)


class SshUserPart(unittest.TestCase):
    def assertRefused(self, url, pattern=REFUSED):
        with self.assertRaisesRegex(WorkspacePolicyError, pattern) as caught:
            _repo_id(url)
        self.assertNotIn(E, str(caught.exception), "the remote is never echoed")

    def test_users_an_ssh_client_rereads_are_refused(self):
        self.assertEqual(len(CLIENT_REREAD), 11)
        for label, url in CLIENT_REREAD.items():
            with self.subTest(form=label):
                self.assertTrue(workspace_policy.REMOTE.fullmatch(url), "premise: REMOTE alone still matches it")
                self.assertRefused(url)

    def test_shell_metacharacters_and_controls_in_an_ssh_user_are_refused(self):
        for label, url in ALSO_REFUSED.items():
            with self.subTest(form=label):
                # A control character is refused for any remote user since UR-3, before the ssh rule is reached.
                self.assertRefused(url, f"{REFUSED}|Unicode line separator" if "control" in label or "separator" in label
                                   else REFUSED)

    def test_ordinary_users_and_the_registered_spellings_still_match(self):
        for label, url in {**KEPT, **AUTHORITY_TESTS.LEGITIMATE, **AUTHORITY_TESTS.SPELLINGS}.items():
            with self.subTest(form=label):
                self.assertEqual(_repo_id(url), SLUG)
        self.assertIsNone(_repo_id(f"ssh://git{AT}{E}/{SLUG}.git"), "an ordinary user on another host is still None")


class SshUserWorktree(unittest.TestCase):
    """The reviewer's PoC e2e_url_identity.py case B on a synthetic linked worktree."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2u-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.environ = {"GAIE_HOME": str(self.base / "gaie-home")}
        self.count = 0

    def worktree(self, origin):
        self.count += 1
        source = self.base / f"s{self.count}"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("x = 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "config", "--", "remote.origin.url", origin)
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        work = self.base / f"w{self.count}"
        git(source, "worktree", "add", "-qb", f"codex/gaie-upgrade-rf2u{self.count}", str(work))
        work.chmod(0o700)
        return work

    def test_git_hands_the_whole_user_part_to_the_ssh_client(self):
        """Premise, measured: the ssh client named plink receives telnet:evil.example:23<at>github.com as one argument."""
        work = self.worktree(CLIENT_REREAD["ssh telnet:evil:23 before github.com"])
        log = self.base / "argv.log"
        plink = self.base / "bin" / "plink"
        plink.parent.mkdir()
        plink.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\nexit 1\n")
        plink.chmod(0o700)
        git(work, "fetch", "origin", extra={"GIT_SSH": str(plink)}, check=False)
        self.assertIn(f"telnet:{E}:23{AT}github.com", log.read_text().split("\n"))

    def test_a_rereadable_ssh_user_gets_no_write_scope_and_no_registered_route(self):
        for label in ("ssh telnet:evil:23 before github.com", "ssh dropbear multihop evil,git", "scp raw,x (same host)"):
            work = self.worktree(CLIENT_REREAD[label])
            with self.subTest(form=label):
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                    validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")
                with self.assertRaisesRegex(upgrade_engine.UpgradeError, "cannot be ruled out"):
                    upgrade_engine.route_command("upgrade the system", environ=self.environ, workspace=str(work))
        control = self.worktree(f"ssh://git{AT}github.com/{SLUG}.git")
        self.assertEqual(validate_workspace(control, intent="upgrade", expected_repository=f"https://github.com/{SLUG}").checkout,
                         control)
        routed = upgrade_engine.route_command("upgrade the system", environ=self.environ, workspace=str(control))
        self.assertEqual((routed["project"], routed["target_resolution"]), ("biz-pulse-ar", "registered-project-origin"))


if __name__ == "__main__":
    unittest.main()
