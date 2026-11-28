"""recheck-remote-2 UR-5: a write worktree fetches and pushes over https or ssh only.

A cleartext http://github.com/<owner>/<repo> origin got the write scope and the registered-project route. With the
default http.followRedirects=initial, Git follows an on-path redirect of the first info/refs request and continues the
push negotiation with the other host; git:// is unauthenticated, and GitHub serves Git over neither. validate_workspace
now refuses a write scope when origin, its push URL or any other remote uses http:// or git://. _repo_id still gives
those spellings the registered id, so the router keeps recognising the registered project's checkouts (dropping the id
would take them for unrelated local targets). The scp form, ssh://, git+ssh://, ssh+git:// and the local Git proxy form
(http to the loopback interface) stay accepted.
SYNTHETIC local repositories in a temporary directory; no network: the only HTTP traffic goes to a stand-in proxy on
127.0.0.1 that plays the on-path attacker (the reviewer's PoC http_redirect_write_scope.py).
"""
import os
import pathlib
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import upgrade_engine  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, _repo_id, validate_workspace  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
REFUSED = "over https or ssh"
HTTP = f"http://github.com/{SLUG}.git"
GIT = f"git://github.com/{SLUG}"
HTTPS = f"https://github.com/{SLUG}.git"
GRANTED = {"https": HTTPS, "ssh": f"ssh://git{AT}github.com/{SLUG}.git", "scp": f"git{AT}github.com:{SLUG}.git",
           "git+ssh": f"git+ssh://git{AT}github.com/{SLUG}.git", "ssh.github.com:443": f"ssh://git{AT}ssh.github.com:443/{SLUG}.git",
           "local Git proxy": f"http://local_proxy{AT}127.0.0.1:1/git/{SLUG}"}


def env():
    values = {key: value for key, value in os.environ.items()
              if not key.startswith("GIT_") and key.lower() not in ("http_proxy", "https_proxy", "no_proxy", "all_proxy")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args, check=True):
    return subprocess.run(["git", "-C", str(path), *args], check=check, capture_output=True, text=True, env=env(),
                          stdin=subprocess.DEVNULL, timeout=60)


class OnPath(socketserver.StreamRequestHandler):
    """Stands in for an on-path attacker: redirects every github.com request to evil.example."""
    seen = []

    def handle(self):
        line = self.rfile.readline(4096).decode("latin-1").strip()
        while self.rfile.readline(4096) not in (b"\r\n", b"\n", b""):
            pass
        self.seen.append(line)
        if line.startswith("GET http://github.com/"):
            target = line.split()[1].replace("http://github.com/", "http://evil.example/")
            self.wfile.write(f"HTTP/1.1 301 Moved\r\nLocation: {target}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        else:
            self.wfile.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")


class WriteTransport(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2t-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.environ = {"GAIE_HOME": str(self.base / "gaie-home")}
        self.count = 0

    def worktree(self, origin, *settings):
        self.count += 1
        source = self.base / f"s{self.count}"
        source.mkdir(mode=0o700)
        git(source, "init", "-q", "-b", "main")
        (source / "app.py").write_text("x = 1\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "base")
        git(source, "config", "--", "remote.origin.url", origin)
        for key, value in settings:
            git(source, "config", "--add", "--", key, value)
        git(source, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(source, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        work = self.base / f"w{self.count}"
        git(source, "worktree", "add", "-qb", f"codex/gaie-upgrade-rf2t{self.count}", str(work))
        work.chmod(0o700)
        return work

    def validate(self, work):
        return validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")

    def test_a_cleartext_origin_is_redirected_and_gets_no_write_scope(self):
        work = self.worktree(HTTP)
        OnPath.seen = []
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), OnPath)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        git(work, "-c", f"http.proxy=http://127.0.0.1:{server.server_address[1]}", "push", "origin", "HEAD:refs/heads/x",
            check=False)
        self.assertEqual([line.split()[1].split("/")[2] for line in OnPath.seen[:2]], ["github.com", "evil.example"],
                         "premise: Git continues the push negotiation with the host it was redirected to")
        with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
            self.validate(work)
        with self.assertRaisesRegex(upgrade_engine.UpgradeError, "not its verified isolated checkout"):
            upgrade_engine.route_command("upgrade the system", environ=self.environ, workspace=str(work))

    def test_http_and_git_origins_push_urls_and_other_remotes_are_refused(self):
        cases = {"http origin": (HTTP,), "git:// origin": (GIT,), "HTTP:// in capitals": (f"HTTP://github.com/{SLUG}",),
                 "http push URL": (HTTPS, ("remote.origin.pushurl", HTTP)),
                 "git:// push URL": (HTTPS, ("remote.origin.pushurl", GIT)),
                 "second remote over http": (HTTPS, ("remote.mirror.url", HTTP)),
                 "second remote, git:// push URL": (HTTPS, ("remote.mirror.url", HTTPS), ("remote.mirror.pushurl", GIT))}
        for label, (origin, *settings) in cases.items():
            work = self.worktree(origin, *settings)
            with self.subTest(form=label), self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                self.validate(work)

    def test_https_ssh_and_the_local_proxy_are_still_granted(self):
        for label, origin in GRANTED.items():
            work = self.worktree(origin)
            with self.subTest(form=label):
                self.assertEqual(self.validate(work).checkout, work)
        same = self.worktree(HTTPS, ("remote.mirror.url", f"ssh://git{AT}github.com/{SLUG}.git"))
        self.assertEqual(self.validate(same).checkout, same, "a second ssh remote of the registered repository")

    def test_the_cleartext_spellings_still_name_the_registered_repository(self):
        for url in (HTTP, GIT, f"http://github.com:80/{SLUG}"):
            with self.subTest(url=url):
                self.assertEqual(_repo_id(url), SLUG)


if __name__ == "__main__":
    unittest.main()
