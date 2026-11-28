"""recheck-remote NEW-1: a remote whose authority Git's own parser rewrites never names a registered project.

Git percent-decodes a whole ssh://, git+ssh://, ssh+git:// or git:// URL before it splits the host from the path
(connect.c parse_connect_url), and it unwraps a leading [..] in the host part of URLs and of the scp form
(host_end), dropping what follows the ]. workspace_policy._repo_id read the host after the @, so an ssh:// URL
to github.com/<owner>/<repo> whose user info is evil.example%2f, and [evil.example]@github.com:<owner>/<repo>,
normalised to the registered owner/name, validate_workspace granted a write scope and upgrade_engine.route_command
took the worktree for the registered project, while Git fetched from and pushed to evil.example. _repo_id now refuses any authority
(URL or scp) that holds [ or ], and any % in the authority of a URL whose scheme is not http or https. libcurl
splits an https or http authority before it decodes it, and Git never decodes the scp form, so a % in their user
info keeps its meaning. SYNTHETIC local repositories in a temporary directory; no network. The host Git contacts
for every row was measured offline by the reviewer's url_matrix.py (recording proxy, logging GIT_SSH_COMMAND and
core.gitProxy; Git 2.43.0, libcurl 8.5.0); that run is not part of this test.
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


def _spellings():
    spec = importlib.util.spec_from_file_location("gaie_remote_fixes_2_spellings", ROOT / "tests/test_recheck_fixes_repo_id.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SPELLINGS


SPELLINGS = _spellings()
SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)  # remotes with user info are joined at run time: no e-mail- or credential-shaped literal here
E = "evil.example"
# The 12 FALSE-MATCH rows of url_matrix.py on 2e6dd11: _repo_id gave the registered id, Git contacted evil.example.
FALSE_MATCHES = {
    "ssh %2f in user info": f"ssh://{E}%2f{AT}github.com/{SLUG}.git",
    "ssh user%40host%2f in user info": f"ssh://git%40{E}%2f{AT}github.com/{SLUG}.git",
    "git+ssh %2f in user info": f"git+ssh://{E}%2f{AT}github.com/{SLUG}.git",
    "ssh+git %2f in user info": f"ssh+git://{E}%2f{AT}github.com/{SLUG}.git",
    "git:// %2f in user info": f"git://{E}%2f{AT}github.com/{SLUG}",
    "ssh %2F upper in user info": f"ssh://{E}%2F{AT}github.com/{SLUG}.git",
    "ssh %5b..%5d user info": f"ssh://%5b{E}%5d{AT}github.com/{SLUG}.git",
    "ssh [host]@github.com": f"ssh://[{E}]{AT}github.com/{SLUG}.git",
    "git:// [host]@github.com": f"git://[{E}]{AT}github.com/{SLUG}",
    "git+ssh [host]@github.com": f"git+ssh://[{E}]{AT}github.com/{SLUG}.git",
    "scp [host]@github.com:": f"[{E}]{AT}github.com:{SLUG}.git",
    "scp [git@host]@github.com:": f"[git{AT}{E}]{AT}github.com:{SLUG}.git",
}
# Git contacts github.com/<owner>/<repo> for these, but _repo_id gave None ("not GitHub"); now refused.
BRACKETED_GITHUB = {
    "ssh git@[github.com]": f"ssh://git{AT}[github.com]/{SLUG}.git",
    "ssh [git@github.com]": f"ssh://[git{AT}github.com]/{SLUG}.git",
    "git:// [github.com]": f"git://[github.com]/{SLUG}",
    "scp [git@github.com]:": f"[git{AT}github.com]:{SLUG}.git",
    "scp git@[github.com]:": f"git{AT}[github.com]:{SLUG}.git",
    "scp [github.com]:": f"[github.com]:{SLUG}.git",
}
# Other bracket and decoded-percent forms: refused although Git happens to contact github.com or nothing at all.
ALSO_REFUSED = {
    "ssh %3f in user info": f"ssh://{E}%3f{AT}github.com/{SLUG}.git",
    "ssh %3a in user info": f"ssh://{E}%3a2222{AT}github.com/{SLUG}.git",
    "ssh %00 in user info": f"ssh://{E}%00{AT}github.com/{SLUG}.git",
    "https [host]@github.com": f"https://[{E}]{AT}github.com/{SLUG}.git",
    "http [::1]@github.com": f"http://[::1]{AT}github.com/{SLUG}",
    "scp [host:2222]@github.com:": f"[{E}:2222]{AT}github.com:{SLUG}.git",
    "https [github.com]": f"https://[github.com]/{SLUG}.git",
    "https github.com@[::1]": f"https://github.com{AT}[::1]/{SLUG}.git",
    "scp IPv6 zone": f"git{AT}[fe80::1%lo]:{SLUG}.git",
    "lone ] in ssh user info": f"ssh://{E}]{AT}github.com/{SLUG}.git",
    "percent in an ssh URL to another host": f"ssh://github.com%2f{AT}gitlab.com/{SLUG}.git",
    "SSH scheme in capitals": f"SSH://{E}%2f{AT}github.com/{SLUG}.git",
}
# The 19 MATCH-OK rows of url_matrix.py with this fix, less scp a@b@github.com (remote-fixes-3 item 3): Git contacts github.com/<owner>/<repo>.
LEGITIMATE = {
    "https %2f in user info": f"https://{E}%2f{AT}github.com/{SLUG}.git",
    "http %2f in user info": f"http://{E}%2f{AT}github.com/{SLUG}",
    "ssh git:x@github.com": f"ssh://git:x{AT}github.com/{SLUG}.git",
    "scp github.com:path (no user)": f"github.com:{SLUG}.git",
    # "scp a@b@github.com" is refused since remote-fixes-3 item 3 (tests/test_remote_fixes_3_ssh_user.py).
    "scp evil?@github.com:": f"{E}?{AT}github.com:{SLUG}.git",
    "scp caps": f"GIT{AT}GITHUB.COM:{SLUG}.git",
    "https trailing dot": f"https://github.com./{SLUG}.git",
    "ssh trailing dot": f"ssh://git{AT}github.com./{SLUG}.git",
    "scp trailing dot": f"git{AT}github.com.:{SLUG}.git",
    "https :443": f"https://github.com:443/{SLUG}.git",
    "https empty port": f"https://github.com:/{SLUG}.git",
    "ssh :22": f"ssh://git{AT}github.com:22/{SLUG}.git",
    "ssh empty port": f"ssh://git{AT}github.com:/{SLUG}.git",
    "ssh.github.com :443": f"ssh://git{AT}ssh.github.com:443/{SLUG}.git",
    "control https": f"https://github.com/{SLUG}.git",
    "control ssh": f"ssh://git{AT}github.com/{SLUG}.git",
    "control scp": f"git{AT}github.com:{SLUG}.git",
    "control git": f"git://github.com/{SLUG}",
}
# The six origins of the reviewer's end-to-end PoC (ssh_userinfo_write_scope.py).
POC_ORIGINS = ("ssh %2f in user info", "ssh user%40host%2f in user info", "ssh [host]@github.com",
               "scp [host]@github.com:", "scp [git@host]@github.com:", "git:// %2f in user info")


def git(path, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
               GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
               GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid")
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True, env=env).stdout


class GitRewrittenAuthority(unittest.TestCase):
    def assertRefused(self, url):
        with self.assertRaises(WorkspacePolicyError) as caught:
            _repo_id(url)
        message = str(caught.exception)
        self.assertNotIn(E, message, "the remote is never echoed")
        self.assertNotIn("%", message, "the remote is never echoed")
        return message

    def test_the_twelve_false_matches_are_refused(self):
        self.assertEqual(len(FALSE_MATCHES), 12)
        for label, url in FALSE_MATCHES.items():
            with self.subTest(form=label):
                self.assertTrue(workspace_policy.REMOTE.fullmatch(url), "premise: REMOTE alone still matches it")
                self.assertRegex(self.assertRefused(url), "square bracket|percent-decodes")

    def test_a_bracketed_github_host_is_refused_not_taken_for_another_host(self):
        for label, url in BRACKETED_GITHUB.items():
            with self.subTest(form=label):
                self.assertRegex(self.assertRefused(url), "square bracket")

    def test_other_bracket_and_decoded_percent_forms_are_refused(self):
        for label, url in ALSO_REFUSED.items():
            with self.subTest(form=label):
                self.assertRefused(url)

    def test_the_legitimate_spellings_still_name_the_repository(self):
        self.assertEqual(len(LEGITIMATE), 18)
        for label, url in LEGITIMATE.items():
            with self.subTest(form=label):
                self.assertEqual(_repo_id(url), SLUG)
        self.assertEqual(len(SPELLINGS), 19)
        for label, url in SPELLINGS.items():
            with self.subTest(form=label):
                self.assertEqual(_repo_id(url), SLUG)

    def test_unrelated_remotes_and_local_paths_are_unchanged(self):
        for value in (f"ssh://git{AT}{E}/{SLUG}.git", f"https://gitlab.com/{SLUG}.git", f"https://x%2f{AT}gitlab.com/{SLUG}",
                      f"git%2e{AT}gitlab.com:{SLUG}.git", f"file:///srv/git/[x]/{SLUG}.git", f"/srv/git/[x]/{SLUG}.git",
                      f"/srv/git/%5b/{SLUG}.git"):
            with self.subTest(value=value):
                self.assertIsNone(_repo_id(value))
        self.assertEqual(_repo_id(SLUG), SLUG, "a plain owner/name is still an id")


class RewrittenOriginGetsNoWriteScope(unittest.TestCase):
    """The reviewer's PoC: a linked worktree whose fetch and push origin Git sends to evil.example."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2a-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.environ = {"GAIE_HOME": str(self.base / "gaie-home")}
        self.count = 0

    def worktree(self, origin):
        self.count += 1
        source = self.base / f"s{self.count}"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("def f():\n    return 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "remote", "add", "origin", origin)
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        work = self.base / f"w{self.count}"
        git(source, "worktree", "add", "-qb", f"codex/gaie-upgrade-rf2a{self.count}", str(work))
        work.chmod(0o700)
        return work

    def test_a_rewritten_origin_is_refused_a_write_scope_and_a_registered_route(self):
        for label in POC_ORIGINS:
            work = self.worktree(FALSE_MATCHES[label])
            with self.subTest(form=label):
                with self.assertRaisesRegex(WorkspacePolicyError, "square bracket|percent-decodes"):
                    validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")
                with self.assertRaisesRegex(upgrade_engine.UpgradeError, "cannot be ruled out"):
                    upgrade_engine.route_command("upgrade the system", environ=self.environ, workspace=str(work))
        control = self.worktree(LEGITIMATE["control ssh"])
        scope = validate_workspace(control, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")
        self.assertEqual(scope.checkout, control)
        routed = upgrade_engine.route_command("upgrade the system", environ=self.environ, workspace=str(control))
        self.assertEqual((routed["project"], routed["target_resolution"]), ("biz-pulse-ar", "registered-project-origin"))


if __name__ == "__main__":
    unittest.main()
