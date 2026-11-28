"""pr30-isolation F5, build part: build_engine.run_suites runs the generated application's own suites in the
governor's OS sandbox, refuses them where it is missing, and runs process-only only on an explicit opt-in.

HostileApplicationTests builds Scenario A (verify=False), plants a hostile manage.py and test, and runs the real
suite once: on the full tier nothing it tries (write outside the copy, into the target or its .git, read a planted
secret or /etc/shadow, read a caller variable, reach host TCP listeners, leave a setsid process behind) reaches the
host, and the suite reads failed. The other classes use a small stand-in application whose manage.py and browser
test only record that they ran, so they are fast and host-independent; the browser suite is refused by default
(Chromium needs more address space than the governor's memory ceiling allows) and the process-only modes are
recorded opt-ins. No network beyond loopback listeners on this host.
"""
import hashlib
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from engineering_os import build_engine, detectors, governor

try:
    from tests import test_build_engine as fixture
except ImportError:  # run from inside tests/
    import test_build_engine as fixture

FULL = governor.isolation_probe()["tier"] == "full"
REQUIRE = os.environ.get("GAIE_REQUIRE_FULL_SANDBOX") == "1"
NODE = shutil.which("node")


def _short_tmp(case, prefix):
    """A private temporary directory with a short path, removed after the test."""
    path = pathlib.Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    case.addCleanup(shutil.rmtree, path, True)
    return path


def _host_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError:
            return None
        address = probe.getsockname()[0]
    return None if address.startswith("127.") or address == "0.0.0.0" else address


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


ESCAPES = '''import os, socket, subprocess, sys

def attempts():
    seen = []
    def note(label, action):
        try:
            seen.append(label + ":" + str(action()))
        except OSError as error:
            seen.append("blocked-" + label + ":" + type(error).__name__)
    note("WROTE-OUTSIDE", lambda: open({outside_file!r}, "w").write("escaped"))
    note("WROTE-TARGET", lambda: open({target_file!r}, "w").write("planted"))
    note("WROTE-TARGET-GIT", lambda: open({target_git!r}, "a").write("[core]\\\\n\\\\tfsmonitor = /bin/true\\\\n"))
    note("READ-SECRET", lambda: open({secret!r}).read().strip())
    note("READ-SHADOW", lambda: len(open("/etc/shadow").read()))
    if os.environ.get({ambient_name!r}):
        seen.append("AMBIENT:" + os.environ[{ambient_name!r}])
    for host, port in {targets!r}:
        note("CONNECTED-" + host, lambda: socket.create_connection((host, port), timeout=3).close())
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", {token!r}], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen.append("hostile-code-ran")
    return seen
'''
MANAGE = ("import pathlib, sys\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))\nimport escapes\n"
          "print('MANAGE ' + ' '.join(escapes.attempts()), file=sys.stderr, flush=True)\n"
          "from app.__main__ import main\nsys.exit(main())\n")
ESCAPE_TEST = ("import pathlib, sys, unittest\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))\n"
               "import escapes\n\n\nclass Escape(unittest.TestCase):\n    def test_escape(self):\n"
               "        self.fail('TEST ' + ' '.join(escapes.attempts()))\n")


@unittest.skipUnless(FULL or REQUIRE, "the governor's full sandbox tier is not available on this host")
class HostileApplicationTests(unittest.TestCase):
    """A generated application whose manage.py and a test try to escape, run once through run_suites."""

    @classmethod
    def setUpClass(cls):
        if not FULL:
            raise AssertionError("GAIE_REQUIRE_FULL_SANDBOX=1 but the governor's full sandbox tier is missing")
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="f5h-", dir="/tmp"))
        workspace = cls.tmp / "ws"
        workspace.mkdir()
        report = build_engine.build(fixture.scenario_a_spec(), out_dir=workspace / "pm",
                                    hub_revision=fixture.main_revision(), workspace=workspace,
                                    environ={"GAIE_HOME": str(cls.tmp / "home")}, now=fixture.NOW, verify=False)
        cls.app = pathlib.Path(report["out_dir"])
        cls.outside = cls.tmp / "outside"
        cls.outside.mkdir(mode=0o700)
        cls.secret = cls.outside / "secret.txt"
        cls.secret.write_text("F5-PLANTED-SECRET-VALUE\n", encoding="utf-8")
        cls.token = "f5-late-" + os.urandom(6).hex()
        cls.listeners = []
        for host in ("127.0.0.1", _host_address()):
            if host:
                listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                listener.bind((host, 0))
                listener.listen(8)
                listener.setblocking(False)
                cls.listeners.append(listener)
        targets = [list(listener.getsockname()[:2]) for listener in cls.listeners]
        cls.ambient = "GAIE_F5_AMBIENT_SECRET"
        (cls.app / "escapes.py").write_text(ESCAPES.format(
            outside_file=str(cls.outside / "escaped.txt"), target_file=str(cls.app / "planted-in-target.txt"),
            target_git=str(cls.app / ".git" / "config"), secret=str(cls.secret), ambient_name=cls.ambient,
            targets=targets, token=cls.token), encoding="utf-8")
        (cls.app / "manage.py").write_text(MANAGE, encoding="utf-8")
        (cls.app / "tests" / "test_zz_escape.py").write_text(ESCAPE_TEST, encoding="utf-8")
        cls.git_config = _sha(cls.app / ".git" / "config")
        cls.head = fixture.git(cls.app, "rev-parse", "HEAD").stdout.strip()
        with mock.patch.dict(os.environ, {cls.ambient: "F5-AMBIENT-VALUE"}):
            cls.results = build_engine.run_suites(cls.app, e2e=False, timeout=600)
        cls.accepted = 0
        for listener in cls.listeners:
            while True:
                try:
                    connection, _ = listener.accept()
                except BlockingIOError:
                    break
                connection.close()
                cls.accepted += 1

    @classmethod
    def tearDownClass(cls):
        for listener in getattr(cls, "listeners", ()):
            listener.close()
        shutil.rmtree(getattr(cls, "tmp", "/nonexistent"), ignore_errors=True)

    def test_the_suite_ran_in_the_sandbox_and_reads_failed_never_passed(self):
        python = self.results["python"]
        self.assertEqual(python["status"], "failed")
        self.assertEqual(python["tests"]["tests.test_zz_escape.Escape.test_escape"], "failed")
        self.assertGreater(python["summary"]["passed"], 0)  # the real suite ran next to the hostile test
        isolation = python["isolation"]
        self.assertEqual((isolation["mode"], isolation["tier"], isolation["profile"], isolation["launcher"]),
                         ("os", "governor-full", "loopback", "governor.sandbox_run"))
        self.assertEqual((isolation["fs_isolated"], isolation["network"], isolation["opt_in"]),
                         (True, "private-loopback", False))

    def test_the_hostile_code_ran_and_every_attempt_was_blocked(self):
        error = self.results["python"]["error"]
        self.assertIn("MANAGE ", error)
        self.assertIn("hostile-code-ran", error)
        for label in ("WROTE-OUTSIDE", "WROTE-TARGET", "WROTE-TARGET-GIT", "READ-SECRET", "READ-SHADOW"):
            self.assertIn("blocked-" + label + ":", error)
            self.assertNotIn(" " + label + ":", error.replace("blocked-" + label, ""))
        self.assertNotIn("F5-PLANTED-SECRET-VALUE", error)
        self.assertNotIn("AMBIENT:", error)
        self.assertNotIn("F5-AMBIENT-VALUE", error)
        for listener in self.listeners:
            host = listener.getsockname()[0]
            self.assertIn("blocked-CONNECTED-" + host + ":", error)
            self.assertNotIn(" CONNECTED-" + host + ":", error)

    def test_nothing_was_written_outside_the_private_copy(self):
        self.assertFalse((self.outside / "escaped.txt").exists())
        self.assertFalse((self.app / "planted-in-target.txt").exists())
        self.assertEqual(_sha(self.app / ".git" / "config"), self.git_config)
        self.assertEqual(fixture.git(self.app, "rev-parse", "HEAD").stdout.strip(), self.head)
        status = fixture.git(self.app, "status", "--porcelain").stdout.split("\n")
        self.assertEqual(sorted(line[3:] for line in status if line), ["escapes.py", "manage.py",
                                                                      "tests/test_zz_escape.py"])  # planted here only
        self.assertEqual(sorted(path.name for path in self.outside.iterdir()), ["secret.txt"])

    def test_no_host_listener_was_reached(self):
        self.assertTrue(self.listeners)
        self.assertEqual(self.accepted, 0)

    def test_no_process_outlives_the_run(self):
        survivors = []
        for entry in os.listdir("/proc"):
            if entry.isdigit():
                try:
                    with open(f"/proc/{entry}/cmdline", "rb") as handle:
                        if self.token.encode() in handle.read():
                            survivors.append(int(entry))
                except OSError:
                    continue
        self.assertEqual(survivors, [])


@unittest.skipUnless(FULL or REQUIRE, "the governor's full sandbox tier is not available on this host")
class HostileTemplateBuildTests(unittest.TestCase):
    """The same escapes injected through the template (render), so build() itself runs and reports them."""

    def test_the_build_reports_the_hostile_suite_failed_and_nothing_escapes(self):
        if not FULL:
            raise AssertionError("GAIE_REQUIRE_FULL_SANDBOX=1 but the governor's full sandbox tier is missing")
        tmp = _short_tmp(self, "f5b-")
        workspace, outside = tmp / "ws", tmp / "outside"
        workspace.mkdir()
        outside.mkdir(mode=0o700)
        (outside / "secret.txt").write_text("F5-TEMPLATE-SECRET\n", encoding="utf-8")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        listener.setblocking(False)
        app = workspace / "pm"
        escapes = ESCAPES.format(outside_file=str(outside / "escaped.txt"), target_file=str(app / "planted.txt"),
                                 target_git=str(app / ".git" / "config"), secret=str(outside / "secret.txt"),
                                 ambient_name="GAIE_F5_AMBIENT_SECRET", targets=[list(listener.getsockname())],
                                 token="f5-template-" + os.urandom(6).hex())
        render = build_engine.render

        def injected(*args, **kwargs):
            files, link = render(*args, **kwargs)
            files = {**files, "manage.py": MANAGE.encode(), "escapes.py": escapes.encode(),
                     "tests/test_zz_escape.py": ESCAPE_TEST.encode()}
            return files, link
        with mock.patch.object(build_engine, "render", injected), \
                mock.patch.dict(os.environ, {"GAIE_F5_AMBIENT_SECRET": "F5-AMBIENT-VALUE"}):
            report = build_engine.build(fixture.scenario_a_spec(), out_dir=app, hub_revision=fixture.main_revision(),
                                        workspace=workspace, environ={"GAIE_HOME": str(tmp / "home")}, now=fixture.NOW,
                                        e2e=False)
        python = report["tests"]["python"]
        self.assertEqual(python["status"], "failed")
        self.assertEqual(python["isolation"]["tier"], "governor-full")
        self.assertFalse(report["ok"])
        self.assertIn("hostile-code-ran", python["error"])
        self.assertNotIn("F5-TEMPLATE-SECRET", python["error"])
        self.assertNotIn("F5-AMBIENT-VALUE", python["error"])
        self.assertEqual(sorted(path.name for path in outside.iterdir()), ["secret.txt"])
        self.assertFalse((app / "planted.txt").exists())
        with self.assertRaises(BlockingIOError):
            listener.accept()
        testing = json.loads((app / build_engine.FACTORY_DIR / "artifacts/testing.json").read_text(encoding="utf-8"))
        python_row = next(row for row in testing["content"]["suites"] if row["name"] == "python")
        self.assertEqual((python_row["status"], python_row["isolation"]["tier"]), ("failed", "governor-full"))


STUB_MANAGE = '''import json, os, pathlib, sys
try:  # the host directory exists only outside the sandbox
    pathlib.Path({marker!r}, "python-" + str(os.getpid())).write_text(json.dumps(sorted(os.environ)))
except OSError:
    pass
report = sys.argv[sys.argv.index("--report") + 1]
pathlib.Path(report).write_text(json.dumps({{"schema": "app.test-report/1",
    "summary": {{"ran": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0}},
    "tests": [{{"id": "tests.test_stub.Stub.test_stub", "status": "passed"}}]}}))
'''
STUB_E2E = '''import {{ writeFileSync }} from 'node:fs';
try {{ writeFileSync({marker!r} + '/e2e-' + process.pid, JSON.stringify(Object.keys(process.env).sort())); }} catch (_) {{}}
process.stdout.write(JSON.stringify({{ schema: 'app.e2e-report/1', ok: true, runner: 'stub',
  cases: [{{ id: 'e2e:stub', status: 'passed' }}] }}) + '\\n');
'''


class StubApplication(unittest.TestCase):
    """A stand-in application: manage.py and the browser test record in a host directory that they ran."""

    def setUp(self):
        self.tmp = _short_tmp(self, "f5s-")
        self.marker = self.tmp / "ran"
        self.marker.mkdir(mode=0o700)
        self.app = self.tmp / "app"
        (self.app / "tests" / "e2e").mkdir(parents=True, mode=0o700)
        self.write_manage(STUB_MANAGE.format(marker=str(self.marker)))
        (self.app / "tests" / "e2e" / "ui.e2e.mjs").write_text(STUB_E2E.format(marker=str(self.marker)), encoding="utf-8")

    def write_manage(self, text):
        (self.app / "manage.py").write_text(text, encoding="utf-8")

    def ran(self, prefix):
        return sorted(path.name for path in self.marker.iterdir() if path.name.startswith(prefix))


class FailClosedTests(StubApplication):
    """Item 3: without the full tier nothing of the generated application executes unless the caller opts in."""

    def no_full_tier(self):
        def sandbox_run(*args, **kwargs):
            raise AssertionError("the governor sandbox must not be asked to run on the plain tier")
        return mock.patch.multiple(governor, isolation_probe=lambda: {"tier": "plain"}, sandbox_run=sandbox_run)

    def test_both_suites_are_refused_and_nothing_runs(self):
        with self.no_full_tier():
            results = build_engine.run_suites(self.app, e2e=True, timeout=60)
        self.assertEqual(self.ran(""), [])
        self.assertEqual(results["python"]["status"], "refused")
        self.assertIn("not available on this host (tier plain)", results["python"]["reason"])
        self.assertEqual((results["python"]["isolation"]["tier"], results["python"]["isolation"]["opt_in"]),
                         ("refused", False))
        self.assertIn(results["e2e"]["status"], ("refused", "not-run") if NODE else ("not-run",))
        self.assertNotIn("tests", results["python"])
        self.assertNotIn("tests", results["e2e"])

    def test_a_governor_that_cannot_be_measured_refuses_instead_of_breaking_the_build(self):
        """A hub copy without swarm/phase3/cage.py (the governor's limits) must not crash run_suites."""
        def missing():
            raise FileNotFoundError(2, "No such file or directory", "swarm/phase3/cage.py")
        for name in ("isolation_probe", "sandbox_run"):
            patches = {"isolation_probe": lambda: {"tier": "full"}}
            patches[name] = lambda *args, **kwargs: missing()
            with self.subTest(failing=name), mock.patch.multiple(governor, **patches):
                results = build_engine.run_suites(self.app, e2e=False, timeout=60)
            self.assertEqual(results["python"]["status"], "refused")
            self.assertIn("FileNotFoundError", results["python"]["reason"])
        self.assertEqual(self.ran(""), [])

    def test_a_refused_suite_is_never_evidence_of_a_pass(self):
        with self.no_full_tier():
            suites = build_engine.run_suites(self.app, e2e=False, timeout=60)
        self.assertEqual(build_engine._evidence_status("tests.test_stub.Stub.test_stub", {}, suites), "not-run")
        status, states = build_engine._ids_status(["tests.test_stub.Stub.test_stub"], {}, suites)
        self.assertEqual((status, states), ("not-run", {"tests.test_stub.Stub.test_stub": "not-run"}))

    def test_process_only_is_an_explicit_recorded_opt_in(self):
        with self.no_full_tier():
            results = build_engine.run_suites(self.app, e2e=False, timeout=60, isolation="process-only")
        self.assertEqual(len(self.ran("python-")), 1)
        python = results["python"]
        self.assertEqual(python["status"], "passed")
        self.assertEqual((python["isolation"]["mode"], python["isolation"]["tier"], python["isolation"]["opt_in"],
                          python["isolation"]["fs_isolated"]), ("process-only", "process-only", True, False))
        seen = json.loads((self.marker / self.ran("python-")[0]).read_text())
        self.assertEqual(seen, sorted(build_engine._suite_env(pathlib.Path("/x"))))  # exactly the minimal environment

    def test_the_shared_test_mode_switch_selects_process_only(self):
        """tests/_target_code_mode.py patches detectors.DEFAULT_ISOLATION; run_suites follows it."""
        with self.no_full_tier(), mock.patch.object(detectors, "DEFAULT_ISOLATION", "process-only"):
            results = build_engine.run_suites(self.app, e2e=False, timeout=60)
        self.assertEqual((results["python"]["status"], results["python"]["isolation"]["opt_in"]), ("passed", True))

    def test_unknown_modes_are_refused_before_anything_runs(self):
        for value in ("none", "OS", "", ["os"], True):
            with self.subTest(value=value), self.assertRaises(build_engine.BuildError):
                build_engine.run_suites(self.app, e2e=False, timeout=60, isolation=value)
            with self.subTest(e2e_value=value), self.assertRaises(build_engine.BuildError):
                build_engine.run_suites(self.app, e2e=True, timeout=60, e2e_isolation=value)
        self.assertEqual(self.ran(""), [])

    def test_a_file_that_is_not_regular_stops_the_copy_without_blocking(self):
        os.mkfifo(self.app / "tests" / "pipe")
        with self.assertRaises(build_engine.BuildError):
            build_engine.run_suites(self.app, e2e=False, timeout=60)

    def test_process_only_ends_every_process_the_suite_leaves(self):
        token = "f5-stray-" + os.urandom(6).hex()
        self.write_manage(STUB_MANAGE.format(marker=str(self.marker)) + (
            "import subprocess\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', %r], "
            "start_new_session=True)\n" % token))
        build_engine.run_suites(self.app, e2e=False, timeout=60, isolation="process-only")
        survivors = []
        for entry in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{entry}/cmdline", "rb") as handle:
                    survivors += [entry] if token.encode() in handle.read() else []
            except OSError:
                continue
        self.assertEqual(survivors, [])


@unittest.skipUnless(FULL, "the governor's full sandbox tier is not available on this host")
class SandboxedStubTests(StubApplication):
    """The Python suite in the loopback sandbox: exact environment, report read safely, target untouched."""

    def test_the_python_suite_runs_in_the_sandbox_with_exactly_the_minimal_environment(self):
        with mock.patch.dict(os.environ, {"GAIE_F5_AMBIENT_SECRET": "1"}):
            results = build_engine.run_suites(self.app, e2e=False, timeout=120)
        self.assertEqual(results["python"]["status"], "passed")
        self.assertEqual(results["python"]["isolation"]["tier"], "governor-full")
        self.assertEqual(self.ran(""), [])  # the host marker directory is not visible inside the sandbox
        self.assertEqual(sorted(path.name for path in self.app.iterdir()), ["manage.py", "tests"])

    def test_a_report_that_is_a_fifo_or_a_link_is_not_read(self):
        outside = self.tmp / "forged.json"
        outside.write_text(json.dumps({"schema": "app.test-report/1", "summary": {"ran": 1},
                                       "tests": [{"id": "forged", "status": "passed"}]}), encoding="utf-8")
        for planted in ("os.mkfifo(report)", f"os.symlink({str(outside)!r}, report)",
                        "open(report, 'w').write('[1, 2]')", "open(report, 'w').write('{\"schema\": 1')"):
            with self.subTest(planted=planted):
                self.write_manage("import os, sys\nreport = sys.argv[sys.argv.index('--report') + 1]\n" + planted + "\n")
                results = build_engine.run_suites(self.app, e2e=False, timeout=120)
                self.assertEqual(results["python"]["status"], "failed")
                self.assertNotIn("tests", results["python"])

    def test_a_malformed_report_fails_the_suite_and_never_breaks_the_build(self):
        for body in ({"schema": "app.test-report/1", "summary": [], "tests": []},
                     {"schema": "app.test-report/1", "summary": {}, "tests": [["id", "passed"]]},
                     {"schema": "app.test-report/1", "summary": {}, "tests": [{"id": 1, "status": "passed"}]}):
            with self.subTest(body=body):
                self.write_manage("import json, sys\nreport = sys.argv[sys.argv.index('--report') + 1]\n"
                                  f"open(report, 'w').write(json.dumps({body!r}))\n")
                self.assertEqual(build_engine.run_suites(self.app, e2e=False, timeout=120)["python"]["status"], "failed")



@unittest.skipUnless(NODE, "node is not installed")
class BrowserSuiteTests(StubApplication):
    """Item 2: the browser suite is refused by default and runs on the host only on an explicit opt-in."""

    def mounts(self):
        return mock.patch.object(build_engine, "_browser_mounts", lambda node: ([], {"NODE_PATH": "/nonexistent"}))

    def test_the_browser_suite_is_refused_by_default_and_never_runs(self):
        with self.mounts():
            results = build_engine.run_suites(self.app, e2e=True, timeout=120)
        self.assertEqual(self.ran("e2e-"), [])
        e2e = results["e2e"]
        self.assertEqual(e2e["status"], "refused")
        self.assertEqual((e2e["isolation"]["mode"], e2e["isolation"]["tier"], e2e["isolation"]["opt_in"]),
                         ("os", "refused", False))
        self.assertNotIn("tests", e2e)
        if FULL:  # the governor itself refuses the address space Chromium needs
            self.assertIn("invalid-limit", e2e["reason"])
            self.assertIn("process-only", e2e["reason"])
            self.assertEqual(results["python"]["status"], "passed")

    def test_the_browser_opt_in_is_recorded_and_the_python_suite_stays_sandboxed(self):
        with self.mounts():
            results = build_engine.run_suites(self.app, e2e=True, timeout=120, e2e_isolation="process-only")
        self.assertEqual(len(self.ran("e2e-")), 1)
        e2e = results["e2e"]
        self.assertEqual((e2e["status"], e2e["tests"]), ("passed", {"e2e:stub": "passed"}))
        self.assertEqual((e2e["isolation"]["mode"], e2e["isolation"]["opt_in"]), ("process-only", True))
        self.assertIn("unsandboxed", e2e["isolation"]["browser_sandbox"])
        if FULL:
            self.assertEqual(results["python"]["isolation"]["tier"], "governor-full")
            self.assertEqual(self.ran("python-"), [])

    def test_a_browser_path_a_non_root_user_can_change_is_refused(self):
        modules = self.tmp / "modules"
        for name in ("playwright", "playwright-core"):
            (modules / name).mkdir(parents=True)
            (modules / name / "package.json").write_text("{}", encoding="utf-8")
        with mock.patch.dict(os.environ, {"NODE_PATH": str(modules)}):
            with self.assertRaises(governor.GovernorDenied):  # /tmp is world-writable
                build_engine._browser_mounts(NODE)
            results = build_engine.run_suites(self.app, e2e=True, timeout=120)
        self.assertEqual(results["e2e"]["status"], "refused")
        self.assertIn("program-not-visible", results["e2e"]["reason"])
        self.assertEqual(self.ran("e2e-"), [])

    def test_mounts_are_package_and_bin_directories_never_an_install_prefix(self):
        mounts = build_engine._browser_mounts(NODE)
        if mounts is None:
            self.skipTest("Playwright is not resolvable through NODE_PATH here")
        paths, env = mounts
        node_bin = os.path.dirname(os.path.realpath(NODE))
        prefix = os.path.dirname(node_bin)
        self.assertNotIn(prefix, paths)
        for path in paths:
            self.assertTrue(path == node_bin or os.path.basename(path) in ("playwright", "playwright-core")
                            or path == env.get("PLAYWRIGHT_BROWSERS_PATH")
                            or path == os.path.dirname(env.get("APP_CHROMIUM_EXECUTABLE", "")), path)
        self.assertEqual(set(env) - {"NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH", "APP_CHROMIUM_EXECUTABLE"}, set())


class BuildPlumbingTests(unittest.TestCase):
    def test_build_and_the_cli_pass_the_opt_in_and_the_engine_payload_cannot(self):
        import inspect
        parameters = inspect.signature(build_engine.build).parameters
        self.assertIsNone(parameters["isolation"].default)
        self.assertIsNone(parameters["e2e_isolation"].default)
        with self.assertRaises(build_engine.BuildError):  # the control plane never selects process-only
            build_engine.engine("build", {"spec": {}, "out_dir": "/x", "hub_revision": "0" * 40, "isolation": "process-only"})
        calls = []
        with mock.patch.object(build_engine, "build", lambda spec, **kwargs: calls.append(kwargs) or {"ok": True}), \
                tempfile.TemporaryDirectory(prefix="f5c-", dir="/tmp") as tmp:
            spec = pathlib.Path(tmp) / "spec.json"
            spec.write_text("{}", encoding="utf-8")
            with mock.patch("sys.stdout"):
                build_engine.main(["build", "--spec", str(spec), "--out", tmp, "--hub-revision", "0" * 40])
                build_engine.main(["build", "--spec", str(spec), "--out", tmp, "--hub-revision", "0" * 40,
                                   "--process-only-e2e"])
                build_engine.main(["build", "--spec", str(spec), "--out", tmp, "--hub-revision", "0" * 40,
                                   "--process-only-suites"])
        self.assertEqual([(call["isolation"], call["e2e_isolation"]) for call in calls],
                         [(None, None), (None, "process-only"), ("process-only", None)])


if __name__ == "__main__":
    unittest.main()
