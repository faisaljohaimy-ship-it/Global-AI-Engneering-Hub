"""remote-fixes-3 item 3: @ and ^ in the user part of a scp-form (or ssh URL) remote are refused (UR-1 parity).

An ssh:// URL with a second @ was already refused (URL_AUTHORITY_DELIMITERS), but the scp form a<at>b<at>github.com:o/r
was granted, and Git hands "a<at>b<at>github.com" to the ssh client as one argument: OpenSSH ends the user at the last
@, a client that ends it at the first contacts b<at>github.com as a host, and Dropbear's dbclient also reads ^ in its
multi-hop destination syntax. SSH_USER_REFUSED now holds @ and ^ for scp and ssh-family users; https users keep them
out of scope (libcurl, not an ssh client). No network: _repo_id only parses.
"""
import pathlib
import sys
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, _repo_id  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
REFUSED = "PuTTY or Dropbear"
PARENT = r"^(?i:telnet):|[,;$`|&<>(){}'\"!*\\\x00-\x20\x7f]"


class ScpUser(unittest.TestCase):
    def test_at_and_caret_in_an_ssh_user_are_refused(self):
        for url in (f"a{AT}b{AT}github.com:{SLUG}.git", f"git{AT}evil.example{AT}github.com:{SLUG}.git",
                    f"evil.example^git{AT}github.com:{SLUG}.git", f"ssh://evil.example^git{AT}github.com/{SLUG}.git",
                    f"git+ssh://a^b{AT}github.com/{SLUG}.git"):
            with self.subTest(url=url):
                self.assertTrue(workspace_policy.REMOTE.fullmatch(url), "premise: REMOTE alone still matches it")
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                    _repo_id(url)
        with unittest.mock.patch.object(workspace_policy, "SSH_USER_REFUSED", __import__("re").compile(PARENT)):
            self.assertEqual(_repo_id(f"a{AT}b{AT}github.com:{SLUG}.git"), SLUG, "premise: the parent granted it")
            self.assertEqual(_repo_id(f"a^b{AT}github.com:{SLUG}.git"), SLUG, "premise: the parent granted it")

    def test_ordinary_users_still_match(self):
        for url in (f"git{AT}github.com:{SLUG}.git", f"ssh://git{AT}github.com/{SLUG}.git",
                    f"https://x-access-token:t^{AT}github.com/{SLUG}.git"):
            with self.subTest(url=url):
                self.assertEqual(_repo_id(url), SLUG)


if __name__ == "__main__":
    unittest.main()
