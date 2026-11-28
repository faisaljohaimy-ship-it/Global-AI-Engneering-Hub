"""recheck-security-2 item 3: a tool binary directly in a top-level directory never exposes that directory.

8a1a577 mounted a tool's "bin directory" (the directory of the resolved `node`) whenever it was root-owned and outside
every home directory. A node binary sitting directly in /opt or /srv made /opt or /srv that directory, and strict layer
children read /opt/otherapp/token and /srv/secrets/token. layers._outside_system now applies the governor's own rule
(governor._mountable_prefix: never a whole top-level directory, never one that holds a scratch root or a home
directory) before the ownership check. The end-to-end cases bind a scratch directory over /srv and /opt inside a
private mount namespace (`unshare --mount`, root only); the host's /srv and /opt are never written.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import governor, layers  # noqa: E402

FULL = governor.isolation_probe()["tier"] == "full"
# Runs inside the private mount namespace: bind the scratch tree over the top-level directory, put node directly in
# it, and report what a strict layer child can read.
CHILD = r'''
import json, os, pathlib, shutil, subprocess, sys, tempfile
sys.path.insert(0, sys.argv[1])
top, stage, repo, secret = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
subprocess.run(["mount", "--make-rprivate", "/"], check=True)
subprocess.run(["mount", "--bind", stage, top], check=True)
os.environ["PATH"] = top + ":" + os.environ.get("PATH", os.defpath)
from engineering_os import layers
scratch = pathlib.Path(tempfile.mkdtemp(prefix="sf3-top-", dir="/tmp"))
probe = "cat %s/secrets/token 2>&1; ls %s 2>&1; node 2>&1 | head -1" % (top, top)
code, output, _, _, isolation = layers._run(["/bin/sh", "-c", probe], root=repo, timeout=60,
                                            workspace=layers._workspace(scratch, "t"), profile="strict")
print("RESULT " + json.dumps({"code": code, "output": output, "isolation": isolation,
                              "read_paths": layers._outside_system([top, os.path.join(top, "bin")])}))
shutil.rmtree(scratch, ignore_errors=True)
'''


class ShapeTests(unittest.TestCase):
    def test_top_level_directories_and_ones_that_hold_a_home_are_never_tool_bin_directories(self):
        with mock.patch.object(layers, "_trusted_dir", return_value=True):
            self.assertEqual(layers._outside_system(["/var", "/mnt", "/"]), [])
            home = os.path.realpath(os.path.expanduser("~"))
            if home.count("/") >= 2:  # a directory that holds the caller's home directory
                self.assertEqual(layers._outside_system([os.path.dirname(home)]), [])
            with tempfile.TemporaryDirectory(prefix="gaie-sf3t-") as folder:
                bin_dir = os.path.join(os.path.realpath(folder), "node22", "bin")
                os.makedirs(bin_dir)
                self.assertEqual(layers._outside_system([bin_dir]), [bin_dir])  # a program's own bin directory
        with tempfile.TemporaryDirectory(prefix="gaie-sf3t-") as folder:  # the ownership rule still applies after it
            self.assertEqual(layers._outside_system([os.path.realpath(folder)]), [])

    def test_the_rule_is_the_governors_own(self):
        calls = []

        def refuse(path, **kwargs):
            calls.append((path, kwargs))
            raise governor.GovernorDenied("program-not-visible", "stand-in")
        with tempfile.TemporaryDirectory(prefix="gaie-sf3t-") as folder, \
                mock.patch.object(governor, "_mountable_prefix", refuse), \
                mock.patch.object(layers, "_trusted_dir", return_value=True):
            self.assertEqual(layers._outside_system([os.path.realpath(folder)]), [])
        self.assertEqual(calls, [(os.path.realpath(os.path.realpath(folder)), {"trusted": True})])


@unittest.skipUnless(os.geteuid() == 0 and shutil.which("unshare") and shutil.which("mount"),
                     "needs root to bind a scratch tree over a top-level directory in a private mount namespace")
class NamespaceTests(unittest.TestCase):
    def setUp(self):
        if not FULL:
            self.skipTest("the strict profile needs the governor's full tier")
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3n-", dir="/tmp")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.secret = "planted-" + os.urandom(8).hex()

    def stage(self):
        stage = self.tmp / "stage"
        (stage / "secrets").mkdir(parents=True)
        (stage / "secrets" / "token").write_text(self.secret, encoding="utf-8")
        (stage / "otherapp").mkdir()
        node = stage / "node"
        node.write_text("#!/bin/sh\necho node-ran\n", encoding="utf-8")
        node.chmod(0o755)
        for path in (self.tmp, stage, stage / "secrets", stage / "otherapp"):
            path.chmod(0o755)
        return stage

    def run_in_namespace(self, top):
        if not os.path.isdir(top) or os.path.islink(top):
            self.skipTest(f"{top} is not a plain directory on this host")
        script = self.tmp / "child.py"
        script.write_text(CHILD, encoding="utf-8")
        done = subprocess.run(["unshare", "--mount", "--propagation", "private", os.path.realpath(sys.executable), "-I",
                               str(script), str(ROOT), top, str(self.stage()), str(self.repo), self.secret],
                              capture_output=True, text=True, timeout=300, cwd=str(self.tmp))
        line = next((line for line in done.stdout.splitlines() if line.startswith("RESULT ")), None)
        if line is None and "Permission denied" in done.stderr + done.stdout:
            self.skipTest("a mount namespace cannot be made here: " + done.stderr[-200:])
        self.assertIsNotNone(line, done.stdout[-800:] + done.stderr[-1500:])
        return json.loads(line[len("RESULT "):])

    def assert_hidden(self, seen, top):
        self.assertEqual((seen["isolation"]["profile"], seen["isolation"]["sandboxed"]), ("strict", True), seen)
        self.assertNotIn(self.secret, seen["output"])
        self.assertNotIn("node-ran", seen["output"])  # the program alone is not mounted either: fail closed
        self.assertEqual(seen["read_paths"], [])

    def test_node_directly_in_srv_exposes_nothing_of_srv(self):
        self.assert_hidden(self.run_in_namespace("/srv"), "/srv")

    def test_node_directly_in_opt_exposes_nothing_of_opt(self):
        self.assert_hidden(self.run_in_namespace("/opt"), "/opt")


if __name__ == "__main__":
    unittest.main()
