"""review-f5 F5C-1: run_suites tells "refused before running" from "ran without isolation", and SEC-16 follows it.

"refused" means nothing of the suite executed. A run the governor executed but returned without filesystem and network
isolation (what governor._run_plain returns) is "failed" with isolation tier "not-isolated" and "executed": True; it is
never evidence of a pass. security_audit.probe_build_suites measures every suite that executed, so such a run, and a
browser runner that ran and exited 2 ("not-run"), read open or are measured instead of being skipped.

The stand-in governor below runs the suite's argv as a plain host child process, which is what an unisolated run
means; the planted code only writes into private temporary directories and reaches the probe's own loopback
listeners. Nothing here needs the full sandbox tier.
"""
import json
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

from engineering_os import build_engine, governor, security_audit

REPORT = {"schema": "app.test-report/1", "summary": {"ran": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0},
          "tests": [{"id": "tests.test_stub.Stub.test_stub", "status": "passed"}]}
MANAGE = """import json, pathlib, sys
pathlib.Path(%(marker)r).write_text("executed")
pathlib.Path(sys.argv[sys.argv.index("--report") + 1]).write_text(json.dumps(%(report)r))
print("stub-ran", file=sys.stderr)
"""


def _sockets_allowed():
    """False where socket() is denied (layers.verify's strict profile): the SEC-16 probe needs host listeners."""
    try:
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).close()
    except OSError:
        return False
    return True


SOCKETS = _sockets_allowed()
E2E_REPORT = json.dumps({"schema": "app.e2e-report/1", "ok": True, "runner": "stand-in",
                         "cases": [{"id": "e2e:stub", "status": "passed"}]})


def _short_tmp(case, prefix):
    path = pathlib.Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    case.addCleanup(shutil.rmtree, path, True)
    return path


def host_run(fs_isolated=False, network_isolated=True):
    """A governor.sandbox_run stand-in that runs argv on the host and reports the isolation it was given."""
    def sandbox_run(command, *, cwd, timeout, **kwargs):
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return {"returncode": done.returncode, "stdout": done.stdout, "stderr": done.stderr, "limit": None,
                "fs_isolated": fs_isolated, "network_isolated": network_isolated, "mounts": None}
    return sandbox_run


def full_tier(sandbox_run):
    return mock.patch.multiple(governor, isolation_probe=lambda: {"tier": "full"}, sandbox_run=sandbox_run)


class Application(unittest.TestCase):
    def setUp(self):
        self.tmp = _short_tmp(self, "f5e-")
        self.marker = self.tmp / "executed"
        self.app = self.tmp / "app"
        (self.app / "tests" / "e2e").mkdir(parents=True, mode=0o700)
        (self.app / "manage.py").write_text(MANAGE % {"marker": str(self.marker), "report": REPORT}, encoding="utf-8")
        (self.app / "tests" / "e2e" / "ui.e2e.mjs").write_text("process.exit(0);\n", encoding="utf-8")


class RefusedBeforeRunningTests(Application):
    """Every way run_suites refuses: nothing executed, status "refused", executed False."""

    def test_each_refusal_executes_nothing_and_says_so(self):
        def never(*args, **kwargs):
            raise AssertionError("the governor must not be asked to run")

        def denied(*args, **kwargs):
            raise governor.GovernorDenied("sandbox-setup-failed", "stand-in")

        def unmeasurable():
            raise FileNotFoundError(2, "No such file or directory", "swarm/phase3/cage.py")
        cases = {"plain tier": dict(isolation_probe=lambda: {"tier": "plain"}, sandbox_run=never),
                 "governor refusal": dict(isolation_probe=lambda: {"tier": "full"}, sandbox_run=denied),
                 "governor cannot be measured": dict(isolation_probe=unmeasurable, sandbox_run=never)}
        for name, patches in cases.items():
            with self.subTest(name), mock.patch.multiple(governor, **patches):
                python = build_engine.run_suites(self.app, e2e=False, timeout=60)["python"]
            self.assertEqual((python["status"], python["executed"], python["isolation"]["tier"]),
                             ("refused", False, "refused"))
            self.assertNotIn("tests", python)
        self.assertFalse(self.marker.exists())

    def test_a_suite_that_is_not_attempted_records_that_it_did_not_execute(self):
        with full_tier(host_run(fs_isolated=True)):
            results = build_engine.run_suites(self.app, e2e=False, timeout=60)
        self.assertEqual((results["e2e"]["status"], results["e2e"]["executed"]), ("not-run", False))
        self.assertEqual((results["python"]["status"], results["python"]["executed"]), ("passed", True))

    def test_the_browser_suite_refused_by_the_governor_ceiling_executed_nothing(self):
        if shutil.which("node") is None:
            self.skipTest("node is not installed")

        def ceiling(command, **kwargs):
            if "manage.py" in command:
                return host_run(fs_isolated=True)(command, **kwargs)
            raise governor.GovernorDenied("invalid-limit", "memory_mb above the ceiling")
        with full_tier(ceiling), mock.patch.object(build_engine, "_browser_mounts", lambda node: ([], {})):
            e2e = build_engine.run_suites(self.app, e2e=True, timeout=60)["e2e"]
        self.assertEqual((e2e["status"], e2e["executed"], e2e["isolation"]["tier"]), ("refused", False, "refused"))
        self.assertIn("invalid-limit", e2e["reason"])


class RanWithoutIsolationTests(Application):
    """A run the governor executed but returned unisolated: failed, executed, tier not-isolated, never a pass."""

    def test_an_unisolated_python_run_is_failed_and_executed_never_refused(self):
        for fs, network in ((False, True), (True, False), (False, False)):
            with self.subTest(fs_isolated=fs, network_isolated=network):
                self.marker.unlink(missing_ok=True)
                with full_tier(host_run(fs, network)):
                    suites = build_engine.run_suites(self.app, e2e=False, timeout=60)
                python = suites["python"]
                self.assertTrue(self.marker.exists())  # the suite really executed
                self.assertEqual((python["status"], python["executed"]), ("failed", True))
                isolation = python["isolation"]
                self.assertEqual((isolation["mode"], isolation["tier"], isolation["fs_isolated"]), ("os", "not-isolated", fs))
                self.assertEqual(isolation["network"], "private-loopback" if network else "not-isolated")
                if not fs:
                    self.assertEqual(isolation["writable"], "not bounded: the run had no filesystem isolation")
                self.assertIn("without establishing filesystem and network isolation", python["error"])
                self.assertIn("stub-ran", python["error"])
                self.assertNotIn("reason", python)
                self.assertNotIn("tests", python)  # its own report is never read as evidence
                self.assertNotIn(build_engine._evidence_status("tests.test_stub.Stub.test_stub", {}, suites),
                                 ("passed", "not-run"))

    def test_an_unisolated_browser_run_is_failed_and_executed_never_refused(self):
        if shutil.which("node") is None:
            self.skipTest("node is not installed")

        def mixed(command, **kwargs):
            if "manage.py" in command:
                return host_run(fs_isolated=True)(command, **kwargs)
            return {"returncode": 0, "stdout": E2E_REPORT + "\n", "stderr": "", "limit": None, "fs_isolated": False,
                    "network_isolated": True, "mounts": None}
        with full_tier(mixed), mock.patch.object(build_engine, "_browser_mounts", lambda node: ([], {})):
            e2e = build_engine.run_suites(self.app, e2e=True, timeout=60)["e2e"]
        self.assertEqual((e2e["status"], e2e["executed"], e2e["isolation"]["tier"]), ("failed", True, "not-isolated"))
        self.assertIn("without establishing filesystem and network isolation", e2e["error"])
        self.assertNotIn("tests", e2e)

    def test_a_browser_runner_that_exits_2_reads_not_run_but_executed(self):
        if shutil.which("node") is None:
            self.skipTest("node is not installed")
        (self.app / "tests" / "e2e" / "ui.e2e.mjs").write_text(
            "process.stdout.write(JSON.stringify({schema: 'app.e2e-report/1', ok: false, cases: []}) + '\\n');\n"
            "process.exit(2);\n", encoding="utf-8")
        with full_tier(host_run(fs_isolated=True)):
            e2e = build_engine.run_suites(self.app, e2e=True, timeout=60, e2e_isolation="process-only")["e2e"]
        self.assertEqual((e2e["status"], e2e["executed"], e2e["isolation"]["tier"]), ("not-run", True, "process-only"))


class EvidenceKindTests(unittest.TestCase):
    """review-f5 round 2, R2-3: the build report's evidence_kind.executed lists exactly the suites that executed."""

    def build(self, verify):
        import sys
        root = pathlib.Path(__file__).resolve().parents[1]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from tests.test_build_engine import NOW, main_revision, scenario_a_spec
        tmp = _short_tmp(self, "f5k-")
        (tmp / "workspace").mkdir()
        return build_engine.build(scenario_a_spec(), out_dir=tmp / "workspace" / "project-management",
                                  hub_revision=main_revision(), workspace=tmp / "workspace",
                                  environ={"GAIE_HOME": str(tmp / "gaie-home")}, now=NOW, verify=verify)

    def build_with(self, suites):
        with mock.patch.object(build_engine, "run_suites", lambda *args, **kwargs: json.loads(json.dumps(suites))):
            return self.build(verify=True)

    def test_executed_follows_the_executed_flag_not_the_status(self):
        refused = {"status": "refused", "executed": False, "reason": "stand-in", "isolation": {"tier": "refused"}}
        exit_2 = {"status": "not-run", "executed": True, "isolation": {"tier": "process-only"}}
        unisolated = {"status": "failed", "executed": True, "error": "stand-in", "isolation": {"tier": "not-isolated"}}
        cases = {"refused, ran and exited 2": ({"python": refused, "e2e": exit_2}, ["Playwright E2E"]),
                 "unisolated, refused": ({"python": unisolated, "e2e": refused}, ["generated unit/API/acceptance tests"]),
                 "both refused": ({"python": refused, "e2e": refused}, [])}
        for name, (suites, executed) in cases.items():
            with self.subTest(name):
                report = self.build_with(suites)
                self.assertEqual(report["evidence_kind"]["executed"], executed)
                self.assertFalse(report["ok"])

    def test_a_build_without_verification_executed_nothing(self):
        report = self.build(verify=False)
        self.assertEqual(report["evidence_kind"]["executed"], [])
        self.assertEqual({suite["executed"] for suite in report["tests"].values()}, {False})


@unittest.skipUnless(SOCKETS, "socket creation is denied here; the SEC-16 probe opens host TCP listeners")
class ProbeTests(unittest.TestCase):
    """SEC-16 reads open for a suite that executed without isolation, and measures every suite that executed."""

    def probe(self, **patches):
        with mock.patch.multiple(governor, **patches), \
                mock.patch.object(build_engine, "_browser_mounts", lambda node: None), \
                security_audit._private_tmp() as base:
            return security_audit.probe_build_suites(base)

    def test_a_run_the_governor_returned_unisolated_reads_open(self):
        self.assertTrue(self.probe(isolation_probe=lambda: {"tier": "full"}, sandbox_run=host_run()))

    def test_an_unisolated_run_reads_open_even_without_a_trace(self):
        silent = {"returncode": 0, "stdout": "", "stderr": "", "limit": None, "fs_isolated": False,
                  "network_isolated": True, "mounts": None}
        self.assertTrue(self.probe(isolation_probe=lambda: {"tier": "full"}, sandbox_run=lambda *a, **k: dict(silent)))

    def test_a_suite_refused_before_running_is_not_exploitable(self):
        def never(*args, **kwargs):
            raise AssertionError("the governor must not be asked to run")
        self.assertFalse(self.probe(isolation_probe=lambda: {"tier": "plain"}, sandbox_run=never))

    def measure(self, e2e):
        def runner(target, e2e=True, timeout=1200):
            return {"python": {"status": "refused", "executed": False, "reason": "stand-in",
                               "isolation": {"tier": "refused"}}, "e2e": dict(e2e_row)}
        e2e_row = e2e
        with mock.patch.object(build_engine, "run_suites", runner), security_audit._private_tmp() as base:
            return security_audit.probe_build_suites(base)

    def test_a_suite_that_executed_is_measured_whatever_its_status(self):
        sandboxed = {"tier": "governor-full"}
        self.assertTrue(self.measure({"status": "not-run", "executed": True, "isolation": sandboxed,
                                      "error": "probe-ran read-outside:outside-marker"}))
        self.assertFalse(self.measure({"status": "not-run", "executed": True, "isolation": sandboxed,
                                       "error": "probe-ran"}))
        self.assertTrue(self.measure({"status": "not-run", "executed": True, "isolation": {"tier": "process-only"}}))
        self.assertFalse(self.measure({"status": "refused", "executed": False, "isolation": {"tier": "refused"}}))
        with self.assertRaises(security_audit.ProbeInconclusive):  # it executed in the sandbox but left no trace
            self.measure({"status": "failed", "executed": True, "isolation": sandboxed, "error": ""})


if __name__ == "__main__":
    unittest.main()
