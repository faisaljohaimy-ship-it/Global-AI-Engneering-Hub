"""recheck-security-2 item 4: the loopback profile mounts the same minimal program set as the strict one.

The loopback profile (layers.LOOPBACK_TESTS, detectors.Sandbox, the build engine's generated suites) still mounted the
whole install prefix of the hub's interpreter and of cmd[0] (governor.interpreter_prefixes / _exec_prefix). With the
hub interpreter installed under ~/.local a loopback child read ~/.local/share/keyrings and ~/.local/etc, which the
strict profile already hid. Now a loopback run resolves cmd[0] on the host like a strict one and mounts, for it and for
the interpreter, only the bin directory, the standard library and the linked libraries; a cmd[0] under a home
directory or in a directory a non-root user can change is refused. Legacy calls (neither strict nor loopback) are
unchanged. Planted values are random per run.
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor  # noqa: E402
from engineering_os.governor import GovernorDenied  # noqa: E402

FULL = governor.isolation_probe()["tier"] == "full"


class Captured(Exception):
    pass


class Fixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="gaie-sf3l-", dir="/tmp")
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name).resolve()
        self.workspace = self.base / "ws"
        self.workspace.mkdir(mode=0o700)
        self.secret = "planted-" + os.urandom(8).hex()

    def prefix(self, name="tool"):
        """<base>/<name> with bin/, lib/python3.12/ (an os.py makes it a standard library) and secrets in share/, etc/."""
        prefix = self.base / name
        for part in ("bin", "lib/python3.12/lib-dynload", "share/keyrings", "etc", "include"):
            (prefix / part).mkdir(parents=True)
        (prefix / "lib/python3.12/os.py").write_text("")
        (prefix / "share/keyrings/login.keyring").write_text(self.secret + "-share\n")
        (prefix / "etc/credentials").write_text(self.secret + "-etc\n")
        return prefix

    def spec(self, cmd, **profile):
        """What pid 1 would mount for one run: the spec _run_full hands to the launcher."""
        seen = {}

        def capture(argv, **kwargs):
            seen["spec"] = json.loads(argv[-1])
            raise Captured()
        env = governor._environment((), str(self.workspace))
        limits = {"cpu_seconds": 5, "memory_mb": 1024, "file_mb": 4, "nofile": 64}
        with mock.patch.object(governor, "_launch", capture), self.assertRaises(Captured):
            governor._run_full(cmd, cwd=str(self.workspace), timeout=5, network=False, env=env,
                               allowed=[str(self.workspace)], readable=[], limits=limits, **profile)
        return seen["spec"]


class PlanTests(Fixture):
    def own(self, prefix):
        exe = prefix / "bin" / "python3.12"
        shutil.copy2(os.path.realpath(sys.executable), exe)
        return (mock.patch.object(sys, "executable", str(exe)), mock.patch.object(sys, "base_prefix", str(prefix)),
                mock.patch.object(sys, "base_exec_prefix", str(prefix)),
                mock.patch.object(governor.sysconfig, "get_path", lambda name: str(prefix / "lib/python3.12")))

    def test_loopback_mounts_the_interpreters_bin_and_stdlib_never_its_prefix(self):
        prefix = self.prefix("python")
        patches = self.own(prefix)
        with patches[0], patches[1], patches[2], patches[3]:
            loopback = self.spec(["sh", "-c", "true"], loopback=True)
            strict = self.spec(["sh", "-c", "true"], strict=True)
            legacy = self.spec(["sh", "-c", "true"])
        shown = set(loopback["readable"]) - {str(self.workspace)}
        self.assertIn(str(prefix / "bin"), shown)
        self.assertIn(str(prefix / "lib/python3.12"), shown)
        self.assertFalse([path for path in shown if path == str(prefix) or any(
            governor._is_inside(path, str(prefix / hidden)) for hidden in ("share", "etc", "include"))], shown)
        self.assertEqual(sorted(loopback["readable"]), sorted(strict["readable"]))  # the same minimal set
        self.assertEqual(loopback["aliases"], strict["aliases"])
        self.assertIn(str(prefix), legacy["readable"])  # legacy calls are unchanged (documented in not_enforced)

    def test_a_loopback_cmd0_under_a_home_directory_is_refused_before_launch(self):
        home = self.base / "home-of-someone"
        tool = home / ".local" / "bin" / "tool"
        tool.parent.mkdir(parents=True)
        shutil.copy2(os.path.realpath("/bin/sh"), tool)
        with mock.patch.dict(os.environ, {"HOME": str(home)}), \
                mock.patch.object(governor, "_foreign_writer", return_value=None), \
                self.assertRaises(GovernorDenied) as caught:
            self.spec([str(tool), "-c", "true"], loopback=True)
        self.assertEqual(caught.exception.reason, "program-not-visible")


@unittest.skipUnless(FULL, "the loopback profile needs the governor's full tier")
class LiveTests(Fixture):
    def loopback(self, cmd):
        return governor.sandbox_run(cmd, cwd=self.workspace, timeout=30, allowed_paths=[self.workspace], loopback=True)

    def test_secrets_under_share_and_etc_of_cmd0s_prefix_stay_hidden_in_loopback(self):
        prefix = self.prefix("tool")
        shutil.copy2(os.path.realpath("/bin/sh"), prefix / "bin" / "tool")
        script = (f"cat {prefix}/share/keyrings/login.keyring {prefix}/etc/credentials 2>/dev/null; echo listing; "
                  f"ls {prefix}")
        with mock.patch.object(governor, "_foreign_writer", return_value=None):  # host-side planning trusts it
            ran = self.loopback([str(prefix / "bin" / "tool"), "-c", script])
        self.assertNotIn(self.secret, ran["stdout"] + ran["stderr"])
        self.assertEqual(ran["stdout"].split("listing\n", 1)[1].split(), ["bin"])
        shown = [row[0] for row in ran["mounts"]["mounts"]]
        self.assertIn(str(prefix / "bin"), shown)
        self.assertFalse([path for path in shown if path in (str(prefix), str(prefix / "share"), str(prefix / "etc"))])

    def test_the_private_loopback_still_works_for_the_interpreter(self):
        """What the loopback profile is for: a server and a client inside one sandbox, run by the interpreter file."""
        code = ("import socket\nserver = socket.socket(); server.bind(('127.0.0.1', 0)); server.listen(1)\n"
                "client = socket.create_connection(server.getsockname(), timeout=5)\nconn, _ = server.accept()\n"
                "client.sendall(b'ping'); print(conn.recv(4).decode())\n")
        ran = self.loopback([os.path.realpath(sys.executable), "-I", "-S", "-c", code])
        self.assertEqual((ran["returncode"], ran["stdout"].strip()), (0, "ping"), ran["stderr"])
        self.assertNotIn("/etc", [row[0] for row in ran["mounts"]["mounts"]])  # hidden, as before


if __name__ == "__main__":
    unittest.main()
