"""review-f5 F5C-3: the private copy each suite runs on holds regular files and directories only.

shutil.copytree(symlinks=True) recreated the application's symbolic links in the copy; inside the OS sandbox a link
to a host path dangles, but on the process-only opt-in the host followed it. Now any link (outside, inside, dangling,
to a directory) and any other non-regular entry refuses the run with BuildError before anything executes; a link that
appears after the check is still refused by the walk over the finished copy. The top-level .git stays excluded.
Stand-in governor calls only record that they were asked; nothing here needs the full sandbox tier.
"""
import os
import pathlib
import shutil
import socket
import stat
import tempfile
import unittest
from unittest import mock

from engineering_os import build_engine, governor


def _short_tmp(case, prefix):
    path = pathlib.Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    case.addCleanup(shutil.rmtree, path, True)
    return path


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = _short_tmp(self, "f5l-")
        self.outside = self.tmp / "outside"
        self.outside.mkdir(mode=0o700)
        (self.outside / "host.txt").write_text("host file\n", encoding="utf-8")
        self.marker = self.tmp / "ran"
        self.app = self.tmp / "app"
        (self.app / "tests" / "deep").mkdir(parents=True, mode=0o700)
        (self.app / "manage.py").write_text(f"open({str(self.marker)!r}, 'w').write('ran')\n", encoding="utf-8")
        (self.app / "tests" / "test_x.py").write_text("X = 1\n", encoding="utf-8")
        self.calls = []

    def governor(self):
        def sandbox_run(command, *, cwd, **kwargs):
            self.calls.append(sorted(str(path.relative_to(cwd)) for path in pathlib.Path(cwd).rglob("*")))
            return {"returncode": 1, "stdout": "", "stderr": "", "limit": None, "fs_isolated": True,
                    "network_isolated": True, "mounts": []}
        return mock.patch.multiple(governor, isolation_probe=lambda: {"tier": "full"}, sandbox_run=sandbox_run)

    def assert_refused(self, name, **kwargs):
        with self.governor(), self.assertRaises(build_engine.BuildError) as caught:
            build_engine.run_suites(self.app, e2e=False, timeout=30, **kwargs)
        self.assertIn(name, str(caught.exception))
        self.assertEqual(self.calls, [])  # nothing was asked to run
        self.assertFalse(self.marker.exists())
        return str(caught.exception)

    def test_a_link_pointing_outside_refuses_the_run_before_anything_executes(self):
        os.symlink(self.outside / "host.txt", self.app / "tests" / "link-to-host")
        message = self.assert_refused("tests/link-to-host")
        self.assertIn("symbolic link", message)
        self.assertNotIn(str(self.outside), message)  # the link target is not echoed

    def test_the_process_only_opt_in_never_follows_a_link_on_the_host(self):
        os.symlink(self.outside / "host.txt", self.app / "link-to-host")
        for kwargs in ({"isolation": "process-only"}, {"e2e_isolation": "process-only"}):
            with self.subTest(**kwargs):
                self.assert_refused("link-to-host", **kwargs)
        self.assertEqual((self.outside / "host.txt").read_text(encoding="utf-8"), "host file\n")

    def test_every_kind_of_link_is_refused(self):
        links = {"tests/deep/to-dir": self.outside, "dangling": self.tmp / "missing",
                 "tests/inside": pathlib.Path("test_x.py"), "tests/deep/up": pathlib.Path("../..")}
        for name, destination in links.items():
            with self.subTest(link=name):
                os.symlink(destination, self.app / name)
                self.assert_refused(name)
                os.unlink(self.app / name)

    def test_a_socket_is_refused_as_not_regular(self):
        path = self.tmp / "s"  # a short path for AF_UNIX
        try:
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError:  # layers.verify's strict profile denies socket()
            self.skipTest("socket creation is denied here")
        with server:
            server.bind(str(path))
            os.rename(path, self.app / "tests" / "sock")
            message = self.assert_refused("tests/sock")
        self.assertIn("not regular", message)

    def test_a_link_that_passes_the_first_check_is_refused_in_the_finished_copy(self):
        os.symlink(self.outside / "host.txt", self.app / "tests" / "late")
        with mock.patch.object(build_engine, "_regular_entries", lambda target: lambda directory, names: []):
            self.assert_refused("tests/late")

    def test_regular_files_and_directories_are_copied_and_the_top_level_git_is_not(self):
        os.symlink(self.outside, self.app / ".git")  # skipped, never followed or copied
        (self.app / "tests" / "deep" / "run.sh").write_text("true\n", encoding="utf-8")
        os.chmod(self.app / "tests" / "deep" / "run.sh", 0o700)
        with self.governor():
            results = build_engine.run_suites(self.app, e2e=False, timeout=30)
        self.assertEqual(results["python"]["status"], "failed")
        self.assertEqual(self.calls, [["manage.py", "tests", "tests/deep", "tests/deep/run.sh", "tests/test_x.py"]])

    def test_the_copy_keeps_the_execute_bit_and_nothing_else(self):
        os.chmod(self.app / "manage.py", 0o755)
        with tempfile.TemporaryDirectory(prefix="f5c-", dir="/tmp") as base:
            app, private = build_engine._private_copy(self.app, pathlib.Path(base), "python")
            self.assertEqual(stat.S_IMODE(os.stat(app / "manage.py").st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(app / "tests" / "test_x.py").st_mode), 0o600)
            self.assertEqual(sorted(os.listdir(private)), ["home", "tmp"])


if __name__ == "__main__":
    unittest.main()
