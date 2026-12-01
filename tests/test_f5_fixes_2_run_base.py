"""review-f5 round 2, R2-1: the suites' copies live in a trusted run base, never under the world-writable /tmp.

node resolves a bare require('playwright') by trying <directory>/node_modules in every directory above the copy before
NODE_PATH. With the copies under /tmp, anyone could plant /tmp/node_modules/playwright and a browser suite opted into
process-only would run it on the host. run_suites now makes its run base fresh (mode 0700, owned by the caller, not a
link, empty) below build_engine.SUITE_RUN_DIR in the caller's home directory, and refuses every suite when that
directory or one above it can be changed by another user or holds a node_modules entry.

The planted trees here are built inside a private directory below the trusted run parent, never in the shared /tmp:
a directory with mode 1777 stands in for /tmp, and its node_modules/playwright writes a marker when it is loaded.
PlantIsLiveTests shows that the plant does run when a copy sits below it, which is what the refusals prevent.
"""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from engineering_os import build_engine, governor

NODE = shutil.which("node")
ROOT_USER = os.geteuid() == 0
REPORT = {"schema": "app.test-report/1", "summary": {"ran": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0},
          "tests": [{"id": "tests.test_stub.Stub.test_stub", "status": "passed"}]}
MANAGE = """import json, pathlib, sys
pathlib.Path(%(marker)r).write_text("executed")
pathlib.Path(sys.argv[sys.argv.index("--report") + 1]).write_text(json.dumps(%(report)r))
"""
# The application's browser test: it loads Playwright the way the template does (createRequire + require).
E2E = """import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
let loaded = 'absent';
try { loaded = require('playwright').planted ? 'planted' : 'vetted'; } catch (_) { /* not resolvable */ }
process.stdout.write(JSON.stringify({ schema: 'app.e2e-report/1', ok: true, runner: 'benign-' + loaded,
  cases: [{ id: 'e2e:benign', status: 'passed' }] }) + '\\n');
"""
PLANTED = "require('node:fs').writeFileSync(%(marker)s, 'planted playwright ran on the host');\n" \
          "module.exports = { planted: true };\n"


def trusted_root(case):
    """A private directory below the trusted run parent (skip where this host has none)."""
    parent, problem = build_engine._run_parent()
    if parent is None:
        case.skipTest(f"no trusted run parent on this host: {problem}")
    path = pathlib.Path(tempfile.mkdtemp(prefix="test-f5r-", dir=parent))
    case.addCleanup(shutil.rmtree, path, True)
    return path


def plant_playwright(directory, marker):
    package = directory / "node_modules" / "playwright"
    package.mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"name": "playwright", "main": "index.js"}), encoding="utf-8")
    (package / "index.js").write_text(PLANTED % {"marker": json.dumps(str(marker))}, encoding="utf-8")


def chown_foreign(case, path):
    """A root user inside a namespace may have no mapping for this optional fixture's IDs."""
    for kind in ("uid", "gid"):
        try:
            text = pathlib.Path(f"/proc/self/{kind}_map").read_text(encoding="ascii")
        except FileNotFoundError:  # hosts without these maps retain the real chown precondition
            continue
        rows = [tuple(map(int, line.split())) for line in text.splitlines()]
        if not rows or any(len(row) != 3 or min(row) < 0 or row[2] == 0 for row in rows):
            raise ValueError(f"invalid {kind} map for the foreign-owner fixture")
        if not any(start <= 65534 < start + count for start, outside, count in rows):
            case.skipTest(f"foreign {kind} 65534 is not mapped in this user namespace; optional ownership fixture unavailable")
    os.chown(path, 65534, 65534)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = trusted_root(self)
        self.host = self.root / "host"
        self.host.mkdir(mode=0o700)
        self.executed, self.planted = self.host / "executed", self.host / "planted"
        self.app = self.root / "app"
        (self.app / "tests" / "e2e").mkdir(parents=True, mode=0o700)
        (self.app / "manage.py").write_text(MANAGE % {"marker": str(self.executed), "report": REPORT}, encoding="utf-8")
        (self.app / "tests" / "e2e" / "ui.e2e.mjs").write_text(E2E, encoding="utf-8")

    def shared_tmp(self):
        """A stand-in for /tmp: world-writable with the sticky bit, holding a planted node_modules/playwright."""
        shared = self.root / "shared-tmp"
        shared.mkdir()
        os.chmod(shared, 0o1777)
        plant_playwright(shared, self.planted)
        return shared

    def run_with_parent(self, parent, **kwargs):
        with mock.patch.object(build_engine, "_run_parent_candidates", lambda: [str(parent)]):
            return build_engine.run_suites(self.app, e2e=kwargs.pop("e2e", NODE is not None), timeout=60,
                                           isolation="process-only", **kwargs)

    def assert_all_refused(self, results, words):
        python, e2e = results["python"], results["e2e"]
        self.assertEqual((python["status"], python["executed"], python["isolation"]["tier"]), ("refused", False, "refused"))
        self.assertIn("run base for the suites is not trusted", python["reason"])
        self.assertIn(words, python["reason"])
        self.assertNotIn("tests", python)
        if NODE is not None:
            self.assertEqual((e2e["status"], e2e["executed"], e2e["isolation"]["tier"]), ("refused", False, "refused"))
            self.assertEqual(e2e["reason"], python["reason"])
        self.assertFalse(self.executed.exists())  # nothing of either suite ran
        self.assertFalse(self.planted.exists())  # the planted playwright never ran


@unittest.skipUnless(NODE, "node is not installed")
class PlantIsLiveTests(Fixture):
    """Positive control: a copy below the /tmp stand-in does load the planted playwright (the R2-1 attack)."""

    def test_node_reaches_a_node_modules_planted_above_the_copy(self):
        copy = self.shared_tmp() / "gaie-build-run-x" / "e2e" / "app"
        shutil.copytree(self.app, copy)
        done = subprocess.run([NODE, "tests/e2e/ui.e2e.mjs"], cwd=copy, capture_output=True, text=True, timeout=60,
                              env={"PATH": build_engine.SUITE_PATH, "HOME": str(self.host)})
        self.assertEqual(json.loads(done.stdout)["runner"], "benign-planted", done.stderr)
        self.assertTrue(self.planted.exists())


class UntrustedParentTests(Fixture):
    """Every way the run parent can be untrusted refuses every suite before anything runs."""

    def test_a_parent_below_a_world_writable_directory_is_refused(self):
        shared = self.shared_tmp()
        self.assert_all_refused(self.run_with_parent(shared / "runs", e2e_isolation="process-only"),
                                "group or world write bit")

    def test_a_parent_whose_ancestor_holds_node_modules_is_refused(self):
        private = self.root / "private"
        private.mkdir(mode=0o700)
        plant_playwright(private, self.planted)
        self.assert_all_refused(self.run_with_parent(private / "runs", e2e_isolation="process-only"),
                                "holds node_modules")

    def test_a_parent_that_is_a_symbolic_link_is_refused(self):
        real = self.root / "real"
        real.mkdir(mode=0o700)
        (self.root / "link").symlink_to(real)
        self.assert_all_refused(self.run_with_parent(self.root / "link"), "is a symbolic link")

    def test_a_parent_through_a_link_into_a_world_writable_directory_is_refused(self):
        shared = self.shared_tmp()
        (self.root / "cache").symlink_to(shared)
        self.assert_all_refused(self.run_with_parent(self.root / "cache" / "runs"), "group or world write bit")

    def test_a_parent_with_a_group_write_bit_is_refused(self):
        loose = self.root / "loose"
        loose.mkdir()
        os.chmod(loose, 0o770)
        self.assert_all_refused(self.run_with_parent(loose), "group or world write bit")

    @unittest.skipUnless(ROOT_USER, "chown to another uid needs root")
    def test_a_parent_owned_by_another_user_is_refused(self):
        foreign = self.root / "foreign"
        foreign.mkdir(mode=0o700)
        chown_foreign(self, foreign)
        self.assert_all_refused(self.run_with_parent(foreign), "belongs to another user")

    def test_without_any_candidate_every_suite_is_refused(self):
        with mock.patch.object(build_engine, "_run_parent_candidates", lambda: []):
            results = build_engine.run_suites(self.app, e2e=NODE is not None, timeout=60, isolation="process-only")
        self.assert_all_refused(results, "no home directory")

    def test_a_run_base_that_fails_its_check_refuses_every_suite(self):
        with mock.patch.object(build_engine, "_run_base_problem", lambda path: f"{path} has mode 0755, not 0700"):
            results = self.run_with_parent(self.root / "runs")
        self.assert_all_refused(results, "not 0700")

    def test_the_browser_suite_disabled_stays_not_run(self):
        results = self.run_with_parent(self.shared_tmp() / "runs", e2e=False)
        self.assertEqual((results["e2e"]["status"], results["e2e"]["executed"]), ("not-run", False))
        self.assertEqual(results["python"]["status"], "refused")
        self.assertFalse(self.executed.exists())


class RunBaseCheckTests(Fixture):
    """_run_base_problem accepts only a directory made fresh for this run."""

    def test_a_fresh_private_directory_is_accepted(self):
        self.assertIsNone(build_engine._run_base_problem(tempfile.mkdtemp(dir=self.root)))

    def test_a_pre_existing_directory_with_content_is_refused(self):
        existing = pathlib.Path(tempfile.mkdtemp(dir=self.root))
        (existing / "e2e").mkdir()
        self.assertIn("not empty", build_engine._run_base_problem(str(existing)))

    def test_a_symbolic_link_is_refused(self):
        (self.root / "base-link").symlink_to(tempfile.mkdtemp(dir=self.root))
        self.assertIn("symbolic link", build_engine._run_base_problem(str(self.root / "base-link")))

    def test_a_base_reached_through_a_linked_parent_is_refused(self):
        real = pathlib.Path(tempfile.mkdtemp(dir=self.root))
        (self.root / "parent-link").symlink_to(real.parent)
        self.assertIn("through a symbolic link",
                      build_engine._run_base_problem(str(self.root / "parent-link" / real.name)))

    def test_a_wrong_mode_is_refused(self):
        for mode in (0o755, 0o750, 0o1777, 0o500):
            with self.subTest(mode=oct(mode)):
                path = tempfile.mkdtemp(dir=self.root)
                os.chmod(path, mode)
                self.assertIn(f"mode {mode:04o}", build_engine._run_base_problem(path))
                os.chmod(path, 0o700)

    def test_a_file_is_refused(self):
        (self.root / "plain").write_text("x", encoding="utf-8")
        self.assertIn("not a directory", build_engine._run_base_problem(str(self.root / "plain")))

    @unittest.skipUnless(ROOT_USER, "chown to another uid needs root")
    def test_another_owner_is_refused(self):
        path = tempfile.mkdtemp(dir=self.root)
        chown_foreign(self, path)
        self.assertIn("another user", build_engine._run_base_problem(path))


class DefaultRunBaseTests(Fixture):
    """With the defaults the copies sit in a fresh 0700 run base below a trusted parent, outside the temp directory."""

    def test_the_copies_live_in_a_fresh_private_base_outside_the_temporary_directory(self):
        seen = []

        def sandbox_run(command, *, cwd, **kwargs):
            base = pathlib.Path(cwd).parent.parent
            info = os.lstat(base)
            seen.append({"base": str(base), "mode": info.st_mode & 0o7777, "uid": info.st_uid,
                         "parent_problem": build_engine._untrusted_directory(str(base.parent))})
            pathlib.Path(command[command.index("--report") + 1]).write_text(json.dumps(REPORT))
            return {"returncode": 0, "stdout": "", "stderr": "", "limit": None, "fs_isolated": True,
                    "network_isolated": True, "mounts": []}
        with mock.patch.multiple(governor, isolation_probe=lambda: {"tier": "full"}, sandbox_run=sandbox_run):
            python = build_engine.run_suites(self.app, e2e=False, timeout=60)["python"]
        self.assertEqual(python["status"], "passed")
        (row,) = seen
        self.assertEqual((row["mode"], row["uid"], row["parent_problem"]), (0o700, os.geteuid(), None))
        self.assertEqual(os.path.dirname(row["base"]), build_engine._run_parent()[0])
        temporary = os.path.realpath(tempfile.gettempdir())
        if temporary != os.path.realpath(os.path.expanduser("~")):
            self.assertFalse(row["base"].startswith(temporary + os.sep), row["base"])
        self.assertFalse(os.path.lexists(row["base"]))  # removed after the run

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_process_only_browser_suite_in_a_trusted_base_never_loads_a_plant_beside_it(self):
        shared = self.shared_tmp()  # a planted playwright elsewhere on the host is not on the walk-up path
        results = self.run_with_parent(self.root / "runs", e2e_isolation="process-only")
        self.assertTrue(shared.is_dir())
        self.assertEqual((results["python"]["status"], results["python"]["executed"]), ("passed", True))
        e2e = results["e2e"]
        self.assertEqual((e2e["status"], e2e["executed"], e2e["isolation"]["tier"]), ("passed", True, "process-only"))
        self.assertNotEqual(e2e["runner"], "benign-planted")
        self.assertFalse(self.planted.exists())


if __name__ == "__main__":
    unittest.main()
