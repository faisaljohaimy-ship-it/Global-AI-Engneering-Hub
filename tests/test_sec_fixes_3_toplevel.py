"""recheck-security-2 item 3: a tool binary directly in a top-level directory never exposes that directory.

8a1a577 mounted a tool's "bin directory" (the directory of the resolved `node`) whenever it was root-owned and outside
every home directory. A node binary sitting directly in /opt or /srv made /opt or /srv that directory, and strict layer
children read /opt/otherapp/token and /srv/secrets/token. layers._outside_system now applies the governor's own rule
(governor._mountable_prefix: never a whole top-level directory, never one that holds a scratch root or a home
directory) before the ownership check. The end-to-end cases bind a scratch directory over /srv and /opt inside a
private mount namespace (`unshare --mount`, root only); the host's /srv and /opt are never written.

recheck-security-3 F1: layers._git_metadata trusted the work tree's untracked .git pointer, so 'gitdir: ~/.ssh' (or a
commondir naming /srv/secrets) mounted that directory read-only into every strict and loopback run. recheck-security-3
F5: a tool's directory is mounted only when it is named bin or sbin (node at /opt/app/node beside /opt/app/.env, or
/opt/app/bin/node -> ../node, showed /opt/app). The pointer is now
honoured only for a real linked worktree (GitPointerTests), checked against scratch repositories only.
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
top, stage, repo, secret, where = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6]
subprocess.run(["mount", "--make-rprivate", "/"], check=True)
subprocess.run(["mount", "--bind", stage, top], check=True)
os.environ["PATH"] = os.path.join(top, where) + ":" + os.environ.get("PATH", os.defpath)
from engineering_os import layers
scratch = pathlib.Path(tempfile.mkdtemp(prefix="sf3-top-", dir="/tmp"))
probe = "cat %s/secrets/token %s/app/.env 2>&1; ls %s 2>&1; node 2>&1 | head -1" % (top, top, top)
code, output, _, _, isolation = layers._run(["/bin/sh", "-c", probe], root=repo, timeout=60,
                                            workspace=layers._workspace(scratch, "t"), profile="strict")
print("RESULT " + json.dumps({"code": code, "output": output, "isolation": isolation,
                              "read_paths": layers._outside_system([top, os.path.join(top, "bin"),
                                                                    os.path.dirname(os.path.realpath(shutil.which("node")))])}))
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
            bin_dir = os.path.join(os.path.realpath(folder), "bin")  # only a bin directory gets this far (F5)
            os.mkdir(bin_dir)
            self.assertEqual(layers._outside_system([bin_dir]), [])
        self.assertEqual(calls, [(bin_dir, {"trusted": True})])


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

    def stage(self, where):
        """node directly in the top-level directory (where ""), in an application directory beside its .env
        ("app"), or in app/bin as a link to ../node ("app/bin"; recheck-security-3 F5)."""
        stage = self.tmp / "stage"
        shutil.rmtree(stage, ignore_errors=True)
        (stage / "secrets").mkdir(parents=True)
        (stage / "secrets" / "token").write_text(self.secret, encoding="utf-8")
        (stage / "otherapp").mkdir()
        (stage / "app" / "bin").mkdir(parents=True)
        (stage / "app" / ".env").write_text(self.secret, encoding="utf-8")
        node = stage / ("node" if where == "" else "app/node")
        node.write_text("#!/bin/sh\necho node-ran\n", encoding="utf-8")
        node.chmod(0o755)
        if where == "app/bin":
            (stage / "app" / "bin" / "node").symlink_to("../node")
        for path in (self.tmp, stage, stage / "secrets", stage / "otherapp", stage / "app", stage / "app" / "bin"):
            path.chmod(0o755)
        return stage

    def run_in_namespace(self, top, where=""):
        if not os.path.isdir(top) or os.path.islink(top):
            self.skipTest(f"{top} is not a plain directory on this host")
        script = self.tmp / "child.py"
        script.write_text(CHILD, encoding="utf-8")
        done = subprocess.run(["unshare", "--mount", "--propagation", "private", os.path.realpath(sys.executable), "-I",
                               str(script), str(ROOT), top, str(self.stage(where)), str(self.repo), self.secret, where],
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

    def test_node_in_an_application_directory_exposes_nothing_of_it(self):
        for top in ("/opt", "/srv"):
            with self.subTest(top=top):
                self.assert_hidden(self.run_in_namespace(top, "app"), top)

    def test_a_bin_link_into_an_application_directory_exposes_nothing_of_it(self):
        self.assert_hidden(self.run_in_namespace("/opt", "app/bin"), "/opt")


GIT = shutil.which("git")


@unittest.skipUnless(GIT, "needs git")
class GitPointerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3g-", dir="/tmp")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.secret = "planted-" + os.urandom(8).hex()
        self.secrets = self.tmp / "secrets"
        self.secrets.mkdir()
        (self.secrets / "token").write_text(self.secret, encoding="utf-8")
        self.tree = self.tmp / "tree"
        self.tree.mkdir()

    def git(self, *args, cwd):
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.tmp), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull}
        subprocess.run([GIT, *args], cwd=cwd, env=env, check=True, capture_output=True, timeout=60)

    def linked(self, parent):
        """A real repository under `parent` and a linked worktree of it at <tmp>/wt; returns (worktree, common)."""
        main = parent / "main"
        main.mkdir(parents=True)
        self.git("init", "-q", cwd=main)
        (main / "a.txt").write_text("a", encoding="utf-8")
        self.git("add", "a.txt", cwd=main)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "a", cwd=main)
        self.git("worktree", "add", "-q", str(self.tmp / "wt"), cwd=main)
        return self.tmp / "wt", str(main / ".git")

    def metadata(self, root):
        refusals = []
        return layers._git_metadata(str(root), refusals), refusals

    def plant(self, text):
        (self.tree / ".git").write_text(text, encoding="utf-8")

    def test_a_real_linked_worktree_mounts_its_git_directory_and_the_common_one(self):
        worktree, common = self.linked(self.tmp / "repo")
        found, refusals = self.metadata(worktree)
        self.assertEqual(found, [os.path.join(common, "worktrees", "wt"), common])
        self.assertEqual(refusals, [])

    def test_a_pointer_to_any_other_directory_mounts_nothing(self):
        for text in (f"gitdir: {self.secrets}\n", "gitdir: /\n", "gitdir: /etc\n", "not a pointer\n"):
            with self.subTest(text=text):
                self.plant(text)
                found, refusals = self.metadata(self.tree)
                self.assertEqual(found, [])
                self.assertEqual(len(refusals), 1)
                self.assertTrue(refusals[0].startswith("git metadata not mounted"))

    def test_a_commondir_indirection_mounts_nothing(self):
        (self.tree / ".gd").mkdir()
        (self.tree / ".gd" / "commondir").write_text(str(self.secrets) + "\n", encoding="utf-8")
        self.plant("gitdir: .gd\n")
        self.assertEqual(self.metadata(self.tree), ([], ["git metadata not mounted: the .git pointer does not name "
                                                         "<common>/worktrees/<name>"]))

    def test_a_forged_worktree_entry_is_checked_against_this_work_tree_and_a_real_common_directory(self):
        entry = self.secrets / "worktrees" / "x"
        entry.mkdir(parents=True)
        (entry / "commondir").write_text("../..\n", encoding="utf-8")
        (entry / "gitdir").write_text(str(self.tree / ".git") + "\n", encoding="utf-8")
        self.plant(f"gitdir: {entry}\n")
        found, refusals = self.metadata(self.tree)
        self.assertEqual(found, [])
        self.assertIn("not a git directory", refusals[0])  # no HEAD, objects/, refs/ in the secrets directory
        worktree, common = self.linked(self.tmp / "repo")  # a real entry of another work tree
        self.plant(f"gitdir: {common}/worktrees/wt\n")
        found, refusals = self.metadata(self.tree)
        self.assertEqual(found, [])
        self.assertIn("another work tree", refusals[0])
        (pathlib.Path(common) / "worktrees" / "wt" / "commondir").write_text(str(self.secrets) + "\n")
        self.assertIn("commondir is not its <common>", self.metadata(worktree)[1][0])

    def test_a_repository_in_a_hidden_directory_of_a_home_directory_is_not_mounted(self):
        home = self.tmp / "home"
        worktree, common = self.linked(home / ".config" / "repos")
        with mock.patch.object(governor, "_home_roots", return_value=[str(home)]):
            found, refusals = self.metadata(worktree)
        self.assertEqual(found, [])
        self.assertIn("hidden directory of a home directory", refusals[0])
        with mock.patch.object(governor, "_home_roots", return_value=[os.path.join(common, "worktrees")]):
            self.assertIn("holds one", self.metadata(worktree)[1][0])  # the common directory holds a home directory
        with mock.patch.object(governor, "_home_roots", return_value=[str(home / ".config")]):
            self.assertEqual(self.metadata(worktree)[0], [os.path.join(common, "worktrees", "wt"), common])

    @unittest.skipUnless(FULL, "the strict profile needs the governor's full tier")
    def test_a_strict_child_cannot_read_what_a_planted_pointer_names(self):
        self.plant(f"gitdir: {self.secrets}\n")
        for path in (self.tmp, self.secrets):
            path.chmod(0o755)
        scratch = pathlib.Path(tempfile.mkdtemp(prefix="sf3g-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, scratch, True)
        code, output, _, _, isolation = layers._run(["/bin/sh", "-c", f"cat {self.secrets}/token 2>&1"], root=self.tree,
                                                    timeout=60, workspace=layers._workspace(scratch, "t"))
        self.assertTrue(isolation["sandboxed"], output)
        self.assertNotIn(self.secret, output)
        self.assertIn("does not name <common>/worktrees/<name>", isolation["git_metadata"])


if __name__ == "__main__":
    unittest.main()
