"""recheck-remote-2 C1: a write worktree's config may not route its push through a proxy or run a credential program.

workspace_policy.DENIED_CONFIG did not cover http.*, remote.<x>.proxy, credential.* or core.askPass (build_engine._git
already refused (credential|http)\\..* and core.askpass on top of it). With the canonical origin in place, a linked
worktree whose common .git/config held http.proxy with http.sslVerify=false (or an attacker http.sslCAInfo, or
remote.origin.proxy with a URL-scoped sslVerify) got the write scope, and a plain `git push` went through that proxy,
which could read it; credential.helper=!<prog> and core.askPass=<prog> ran the program at GitHub's 401. These names
are now refused for write scopes. core.fsmonitor, also in the review, is not part of this change:
tests/test_security_enterprise.py (another lane's file) verifies a worktree whose checkout names an fsmonitor program
as a write workspace whose program never runs during verification; the change is requested from that owner.
SYNTHETIC local repositories in a temporary directory; no network: the proxy premise goes to a recorder on 127.0.0.1
that closes the tunnel at once, and the program premises use `git credential fill`, which contacts nothing.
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

from engineering_os import workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, validate_workspace  # noqa: E402

SLUG = "faisaljohaimy-ship-it/biz-pulse-ar"
AT = chr(64)
REFUSED = "HTTP, proxy and credential settings"
DENIED = ("http.proxy", "http.sslverify", "http.sslcainfo", "http.extraheader", "http.curloptresolve",
          "http.https://github.com/.sslverify", "http.https://github.com/.proxy", "remote.origin.proxy", "remote..proxy",
          "credential.helper", "credential.https://github.com.helper", "credential.username", "core.askpass")
KEPT = ("remote.origin.url", "remote.origin.fetch", "remote.origin.pushurl", "branch.main.remote", "core.bare",
        "core.filemode", "core.logallrefupdates", "gc.auto", "user.name", "https.proxy", "remote.origin.proxyx")


def env():
    values = {key: value for key, value in os.environ.items()
              if not key.startswith("GIT_") and key.lower() not in ("http_proxy", "https_proxy", "no_proxy", "all_proxy")}
    values.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                  GIT_AUTHOR_EMAIL="fixture" + AT + "example.invalid", GIT_COMMITTER_NAME="Fixture",
                  GIT_COMMITTER_EMAIL="fixture" + AT + "example.invalid", GIT_TERMINAL_PROMPT="0")
    return values


def git(path, *args, check=True, stdin=None):
    return subprocess.run(["git", "-C", str(path), *args], check=check, capture_output=True, text=True, env=env(),
                          input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL, timeout=60)


class Recorder(socketserver.StreamRequestHandler):
    seen = []

    def handle(self):
        self.seen.append(self.rfile.readline(4096).decode("latin-1").strip())


class DeniedNames(unittest.TestCase):
    def test_http_proxy_and_credential_names_are_denied(self):
        for key in DENIED:
            with self.subTest(key=key):
                self.assertTrue(workspace_policy.DENIED_CONFIG.fullmatch(key))

    def test_ordinary_names_are_not_denied(self):
        for key in KEPT:
            with self.subTest(key=key):
                self.assertIsNone(workspace_policy.DENIED_CONFIG.fullmatch(key))


class HttpConfigWorktree(unittest.TestCase):
    """The reviewer's PoC http_config_write_scope.py on synthetic linked worktrees."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rf2h-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.marker = self.base / "ran"
        self.program = self.base / "prog.sh"
        self.program.write_text(f"#!/bin/sh\ntouch '{self.marker}'\nexit 0\n")
        self.program.chmod(0o700)
        self.count = 0

    def worktree(self, *settings):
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
        git(source, "worktree", "add", "-qb", f"codex/gaie-upgrade-rf2h{self.count}", str(work))
        work.chmod(0o700)
        for key, value in settings:
            git(source, "config", key, value)
        return work

    def validate(self, work):
        return validate_workspace(work, intent="upgrade", expected_repository=f"https://github.com/{SLUG}")

    def test_a_checkout_proxy_carries_the_plain_push(self):
        """Premise, measured: the push of a worktree whose checkout names http.proxy goes to that proxy."""
        Recorder.seen = []
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Recorder)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        work = self.worktree(("http.proxy", f"http://127.0.0.1:{server.server_address[1]}"), ("http.sslVerify", "false"))
        git(work, "push", "--dry-run", "origin", "HEAD", check=False)
        self.assertEqual(Recorder.seen[:1], ["CONNECT github.com:443 HTTP/1.1"])
        with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
            self.validate(work)

    def test_a_checkout_credential_program_runs_and_is_refused(self):
        """Premise, measured: Git runs credential.helper and core.askPass from the checkout's config."""
        for key, value in (("credential.helper", f"!{self.program}"), ("core.askPass", str(self.program))):
            with self.subTest(key=key):
                self.marker.unlink(missing_ok=True)
                work = self.worktree((key, value))
                git(work, "credential", "fill", stdin="protocol=https\nhost=github.com\n\n", check=False)
                self.assertTrue(self.marker.exists(), "premise: the planted program ran")
                self.marker.unlink()
                with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                    self.validate(work)
                self.assertFalse(self.marker.exists(), "verification ran the program")

    def test_every_poc_setting_is_refused_and_the_control_is_granted(self):
        proxy = "http://127.0.0.1:9"
        for settings in ((("http.proxy", proxy), ("http.sslVerify", "false")),
                         (("remote.origin.proxy", proxy), ("http.https://github.com/.sslVerify", "false")),
                         (("http.proxy", proxy), ("http.sslCAInfo", str(self.program))),
                         (("remote.origin.proxy", proxy),), (("credential.username", "x"),)):
            work = self.worktree(*settings)
            with self.subTest(settings=settings), self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
                self.validate(work)
        control = self.worktree()
        self.assertEqual(self.validate(control).checkout, control)


if __name__ == "__main__":
    unittest.main()
