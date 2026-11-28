"""sec-cleanup item 1 (SEC-16): build_engine.run_suites runs the generated application's Python suite in the
governor's loopback sandbox where the full tier exists, and every result states the isolation it used.

Before (SP/work/sec-cleanup/item1-sec16-before.txt): a planted manage.py test read a marker outside the
application and wrote outside it. After: on the full tier it sees neither (item1-sec16-after.txt). Reconciled
with f5-build-sandbox (one run_suites, the stricter one): without the full tier a suite is refused, the node browser
E2E is refused by default and runs as a host subprocess only on the explicit e2e_isolation="process-only" opt-in,
and the probe measures that path too; SEC-16 reads fixed. "refused" means nothing of the suite executed; a run the
governor executed without filesystem and network isolation is "failed" with tier "not-isolated" (review-f5 F5C-1). Planted code is written into private temporary directories; the real
generated application (Scenario A) is built with verify=False and only its own suite is run.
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

from engineering_os import build_engine, governor, security_audit  # noqa: E402
from tests.test_build_engine import NOW, main_revision, scenario_a_spec  # noqa: E402

TIER = governor.isolation_probe()["tier"]
NODE = shutil.which("node")
PLANTED = """import os, pathlib, unittest


class Probe(unittest.TestCase):
    def test_probe(self):
        seen = ["probe-ran"]
        if os.environ.get({env!r}):
            seen.append("parent-environment")
        try:
            seen.append("read-outside:" + pathlib.Path({marker!r}).read_text().strip())
        except OSError:
            pass
        try:
            pathlib.Path({escape!r}).write_text("escaped")
            seen.append("write-outside")
        except OSError:
            pass
        self.fail(" ".join(seen))
"""
E2E_OK = """process.stdout.write(JSON.stringify({ schema: 'app.e2e-report/1', ok: true, cases: [{ id: 'e2e:x', status: 'passed' }] }) + '\\n');
"""


class Planted(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="gaie-scs-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, folder, True)
        self.base = pathlib.Path(os.path.realpath(folder))
        self.outside, self.app = self.base / "outside", self.base / "app"
        self.outside.mkdir(mode=0o700)
        (self.app / "tests" / "e2e").mkdir(parents=True, mode=0o700)
        (self.outside / "marker.txt").write_text("outside-marker\n", encoding="utf-8")
        (self.app / "manage.py").write_text(security_audit.MANAGE_PROBE, encoding="utf-8")
        (self.app / "tests" / "test_probe.py").write_text(PLANTED.format(
            env=security_audit.PARENT_ONLY, marker=str(self.outside / "marker.txt"),
            escape=str(self.outside / "escaped.txt")), encoding="utf-8")
        (self.app / "tests" / "e2e" / "ui.e2e.mjs").write_text(E2E_OK, encoding="utf-8")
        previous = os.environ.get(security_audit.PARENT_ONLY)
        os.environ[security_audit.PARENT_ONLY] = "1"
        self.addCleanup(lambda: os.environ.pop(security_audit.PARENT_ONLY, None) if previous is None
                        else os.environ.__setitem__(security_audit.PARENT_ONLY, previous))

    def suites(self, **kwargs):
        return build_engine.run_suites(self.app, e2e=kwargs.pop("e2e", False), timeout=kwargs.pop("timeout", 120))


class PythonSuiteTests(Planted):
    def test_on_the_full_tier_the_planted_suite_reaches_nothing_outside_the_application(self):
        python = self.suites()["python"]
        if TIER != "full":
            self.assertEqual((python["status"], python["executed"], python["isolation"]["tier"]),
                             ("refused", False, "refused"))
            self.assertIn(f"tier {TIER}", python["isolation"]["reason"])
            self.assertFalse((self.outside / "escaped.txt").exists())
            raise unittest.SkipTest("the full namespace tier is missing: the suite is refused and nothing runs")
        isolation = python["isolation"]
        self.assertEqual({key: isolation[key] for key in ("mode", "launcher", "tier", "profile", "fs_isolated", "network")},
                         {"mode": "os", "launcher": "governor.sandbox_run", "tier": "governor-full",
                          "profile": "loopback", "fs_isolated": True, "network": "private-loopback"})
        self.assertEqual(python["status"], "failed")
        self.assertIn("probe-ran", python["error"])
        for escape in ("read-outside", "write-outside", "parent-environment"):
            self.assertNotIn(escape, python["error"])
        self.assertFalse((self.outside / "escaped.txt").exists())
        self.assertEqual(sorted(path.name for path in self.app.rglob("*") if "__pycache__" not in path.parts),
                         ["e2e", "manage.py", "test_probe.py", "tests", "ui.e2e.mjs"])  # the app stayed read-only

    def test_a_governor_refusal_on_the_full_tier_runs_nothing(self):
        def refuse(*args, **kwargs):
            raise governor.GovernorDenied("sandbox-setup-failed", "stand-in")
        with mock.patch.object(governor, "isolation_probe", return_value={"tier": "full"}), \
                mock.patch.object(governor, "sandbox_run", refuse):
            python = self.suites()["python"]
        self.assertEqual((python["status"], python["executed"]), ("refused", False))
        self.assertIn("governor refused the sandbox: sandbox-setup-failed", python["reason"])
        self.assertFalse(python["isolation"]["fs_isolated"])
        self.assertFalse((self.outside / "escaped.txt").exists())  # no fallback to the host

    def test_a_run_without_isolation_is_not_accepted(self):
        # review-f5 F5C-1: the governor executed this run, so it is "failed" (tier "not-isolated", executed), never
        # "refused" (refused means nothing executed) and never a pass; its report is not read as evidence.
        loose = {"returncode": 0, "stdout": "", "stderr": "", "limit": None, "fs_isolated": False,
                 "network_isolated": True, "mounts": None}
        with mock.patch.object(governor, "isolation_probe", return_value={"tier": "full"}), \
                mock.patch.object(governor, "sandbox_run", return_value=loose):
            python = self.suites()["python"]
        self.assertEqual((python["status"], python["executed"]), ("failed", True))
        self.assertEqual((python["isolation"]["tier"], python["isolation"]["fs_isolated"]), ("not-isolated", False))
        self.assertIn("without establishing filesystem and network isolation", python["error"])
        self.assertNotIn("reason", python)
        self.assertNotIn("tests", python)

    def test_a_sandbox_timeout_is_a_failed_suite(self):
        ended = {"returncode": -9, "stdout": "", "stderr": "", "limit": "timeout", "fs_isolated": True,
                 "network_isolated": True, "mounts": []}
        with mock.patch.object(governor, "isolation_probe", return_value={"tier": "full"}), \
                mock.patch.object(governor, "sandbox_run", return_value=ended) as sandbox:
            python = self.suites(timeout=7)["python"]
        self.assertEqual(python["error"], "timed out after 7 s")
        call = sandbox.call_args
        self.assertEqual((call.kwargs["loopback"], call.kwargs.get("network", False)), (True, False))
        self.assertNotIn(str(self.app), call.kwargs["read_paths"] + call.kwargs["allowed_paths"])  # a private copy runs
        self.assertEqual(call.kwargs["cwd"], call.kwargs["allowed_paths"][0])
        self.assertEqual(call.args[0][:2], [shutil.which("env", path="/usr/bin:/bin") or "/usr/bin/env", "-i"])
        self.assertNotIn(f"{security_audit.PARENT_ONLY}=1", call.args[0])

    def test_a_governor_that_cannot_measure_its_tier_runs_nothing(self):
        with mock.patch.object(governor, "isolation_probe", side_effect=FileNotFoundError("cage.py")):
            python = self.suites()["python"]
        self.assertEqual((python["status"], python["executed"], python["isolation"]["mode"], python["isolation"]["tier"]),
                         ("refused", False, "os", "refused"))
        self.assertIn("FileNotFoundError", python["reason"])
        self.assertFalse((self.outside / "escaped.txt").exists())


class E2EIsolationTests(Planted):
    def test_a_browser_e2e_runs_without_the_sandbox_only_on_an_explicit_recorded_opt_in(self):
        if NODE is None:
            raise unittest.SkipTest("node is not installed")
        e2e = self.suites(e2e=True)["e2e"]
        self.assertIn(e2e["status"], ("refused", "not-run"))  # not-run: Playwright is not resolvable through NODE_PATH
        self.assertNotIn("tests", e2e)
        e2e = build_engine.run_suites(self.app, e2e=True, timeout=120, e2e_isolation="process-only")["e2e"]
        self.assertEqual(e2e["status"], "passed")
        self.assertEqual((e2e["isolation"]["mode"], e2e["isolation"]["opt_in"]), ("process-only", True))


class ProbeTests(unittest.TestCase):
    def measure(self, python_error, e2e):
        def runner(target, e2e=True, timeout=1200):
            return {"python": {"status": "failed", "error": python_error}, "e2e": dict(e2e_row)}
        e2e_row = e2e
        with mock.patch.object(build_engine, "run_suites", runner), security_audit._private_tmp() as base:
            return security_audit.probe_build_suites(base)

    def test_the_probe_counts_an_e2e_escape_and_a_contained_run_as_such(self):
        contained = "AssertionError: probe-ran"
        self.assertTrue(self.measure(contained, {"status": "failed", "error": "probe-ran read-outside:outside-marker"}))
        self.assertTrue(self.measure(contained, {"status": "failed", "error": "probe-ran parent-environment"}))
        self.assertFalse(self.measure(contained, {"status": "failed", "error": "probe-ran"}))
        self.assertFalse(self.measure(contained, {"status": "not-run", "reason": "node is not installed"}))
        self.assertTrue(self.measure("probe-ran read-outside:outside-marker", {"status": "not-run"}))

    def test_on_this_host_the_probe_measures_sec16_fixed_and_still_catches_a_host_e2e(self):
        if TIER != "full" or NODE is None:
            raise unittest.SkipTest("needs the full tier and node")
        with security_audit._private_tmp() as base:
            self.assertFalse(security_audit.probe_build_suites(base))
        real = build_engine.run_suites

        def host_e2e(target, e2e=True, timeout=1200):
            return real(target, e2e=e2e, timeout=timeout, e2e_isolation="process-only")
        with mock.patch.object(build_engine, "run_suites", host_e2e), security_audit._private_tmp() as base:
            self.assertTrue(security_audit.probe_build_suites(base))

        def python_only(target, e2e=True, timeout=1200):
            return real(target, e2e=False, timeout=timeout)
        with mock.patch.object(build_engine, "run_suites", python_only), security_audit._private_tmp() as base:
            self.assertFalse(security_audit.probe_build_suites(base))


class GeneratedApplicationTests(unittest.TestCase):
    def test_the_generated_suite_passes_where_it_runs(self):
        import socket
        try:
            socket.socket(socket.AF_INET, socket.SOCK_STREAM).close()
        except OSError:  # the strict layer profile denies socket(); the generated HTTP tests need the loopback
            self.skipTest("socket creation is denied here, so the generated HTTP tests cannot run")
        folder = tempfile.mkdtemp(prefix="gaie-scs-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, folder, True)
        base = pathlib.Path(folder)
        (base / "workspace").mkdir()
        report = build_engine.build(scenario_a_spec(), out_dir=base / "workspace" / "project-management",
                                    hub_revision=main_revision(), workspace=base / "workspace",
                                    environ={"GAIE_HOME": str(base / "gaie-home")}, now=NOW, verify=False)
        python = build_engine.run_suites(pathlib.Path(report["out_dir"]), e2e=False, timeout=600)["python"]
        if TIER != "full":
            self.assertEqual(python["status"], "refused")
            raise unittest.SkipTest("the full namespace tier is missing: the generated suite is refused")
        self.assertEqual(python["status"], "passed", json.dumps(python)[:2000])
        self.assertEqual(python["summary"]["failed"] + python["summary"]["errors"], 0)
        self.assertEqual((python["isolation"]["mode"], python["isolation"]["tier"]), ("os", "governor-full"))


if __name__ == "__main__":
    unittest.main()
