"""review-f5 F5E-2: each generated suite runs on its own fresh copy of the application with its own HOME and TMPDIR.

Before the fix both suites shared one writable copy and one private directory, so with only the browser suite opted into
process-only (e2e_isolation="process-only", CLI --process-only-e2e) the sandboxed Python suite could rewrite
tests/e2e/ui.e2e.mjs, plant a module next to the application or under the shared HOME, and the host then ran it.

CrossSuiteSandboxTests is the reviewer's cross_suite scenario through the real governor sandbox (full tier and node
needed). CrossSuiteStandInTests replaces governor.sandbox_run with a stand-in that writes, as the sandboxed Python suite
can, into the paths it was given; the browser suite then runs for real (process-only, node on the host) or through the
same stand-in, so these are fast and need only node. Markers go to private temporary directories.
"""
import json
import os
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from engineering_os import build_engine, governor

FULL = governor.isolation_probe()["tier"] == "full"
NODE = shutil.which("node")
VECTORS = ("e2e-test", "node_modules", ".node_modules")

# The target's browser test: benign; it records its cwd, HOME and TMPDIR and whether a helper module resolves.
BENIGN_E2E = """import { createRequire } from 'node:module';
import { writeFileSync } from 'node:fs';
const require = createRequire(import.meta.url);
let helper = 'absent';
try { require('f5-planted-helper'); helper = 'loaded'; } catch (_) { /* not planted */ }
try { writeFileSync(%(seen)s, JSON.stringify({ cwd: process.cwd(), home: process.env.HOME, tmp: process.env.TMPDIR })); }
catch (_) { /* the host directory is not visible inside a sandbox */ }
process.stdout.write(JSON.stringify({ schema: 'app.e2e-report/1', ok: true, runner: 'benign-' + helper,
  cases: [{ id: 'e2e:benign', status: 'passed' }] }) + '\\n');
"""
HOSTILE_E2E = """import { writeFileSync } from 'node:fs';
writeFileSync(%(marker)s, 'written on the host by a browser test the sandboxed suite planted');
process.stdout.write(JSON.stringify({ schema: 'app.e2e-report/1', ok: true, runner: 'planted',
  cases: [{ id: 'e2e:benign', status: 'passed' }] }) + '\\n');
"""
HELPER = "require('node:fs').writeFileSync(%(marker)s, 'written on the host by a module the sandboxed suite planted');\n"
REPORT = {"schema": "app.test-report/1", "summary": {"ran": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0},
          "tests": [{"id": "tests.test_stub.Stub.test_stub", "status": "passed"}]}
# The same planting as plant() below, done by the generated manage.py inside the real sandbox.
MANAGE = """import json, os, pathlib, sys
app, vector, marker = pathlib.Path.cwd(), %(vector)r, %(marker)r
if vector == "e2e-test":
    (app / "tests" / "e2e" / "ui.e2e.mjs").write_text(%(hostile)r %% {"marker": json.dumps(marker + "-e2e")})
else:
    root = app / "node_modules" if vector == "node_modules" else pathlib.Path(os.environ["HOME"]) / ".node_modules"
    (root / "f5-planted-helper").mkdir(parents=True)
    (root / "f5-planted-helper" / "index.js").write_text(%(helper)r %% {"marker": json.dumps(marker + "-" + vector)})
report = sys.argv[sys.argv.index("--report") + 1]
pathlib.Path(report).write_text(json.dumps(%(report)r))
"""


def _short_tmp(case, prefix):
    path = pathlib.Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    case.addCleanup(shutil.rmtree, path, True)
    return path


def _env_of(command):
    """The NAME=value words env -i receives before the suite's argv."""
    env = {}
    for word in command[2:]:
        if "=" not in word:
            break
        name, value = word.split("=", 1)
        env[name] = value
    return env


def plant(vector, app, home, marker):
    """What a hostile Python suite can do to the paths it may write: rewrite the browser test, or add a module next
    to the application or under HOME (node's require() also searches $HOME/.node_modules)."""
    if vector == "e2e-test":
        (app / "tests" / "e2e" / "ui.e2e.mjs").write_text(HOSTILE_E2E % {"marker": json.dumps(f"{marker}-e2e")})
        return
    root = app / "node_modules" if vector == "node_modules" else home / ".node_modules"
    (root / "f5-planted-helper").mkdir(parents=True)
    (root / "f5-planted-helper" / "index.js").write_text(HELPER % {"marker": json.dumps(f"{marker}-{vector}")})


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = _short_tmp(self, "f5x-")
        self.host = self.tmp / "host"
        self.host.mkdir(mode=0o700)
        self.marker = self.host / "marker"
        self.seen = self.host / "seen.json"
        self.target = self.tmp / "target"
        (self.target / "tests" / "e2e").mkdir(parents=True, mode=0o700)
        self.benign = BENIGN_E2E % {"seen": json.dumps(str(self.seen))}
        (self.target / "tests" / "e2e" / "ui.e2e.mjs").write_text(self.benign, encoding="utf-8")
        self.write_manage("raise SystemExit('replaced by the test')\n")

    def write_manage(self, text):
        (self.target / "manage.py").write_text(text, encoding="utf-8")

    def markers(self):
        return sorted(path.name for path in self.host.iterdir() if path.name.startswith("marker"))

    def assert_target_unchanged(self):
        self.assertEqual((self.target / "tests" / "e2e" / "ui.e2e.mjs").read_text(encoding="utf-8"), self.benign)
        self.assertEqual(sorted(path.name for path in self.target.iterdir()), ["manage.py", "tests"])
        self.assertEqual(sorted(path.name for path in (self.target / "tests").iterdir()), ["e2e"])


@unittest.skipUnless(FULL and NODE, "needs the governor's full sandbox tier and node")
class CrossSuiteSandboxTests(Fixture):
    """manage.py runs in the real sandbox and plants code for a browser suite opted into process-only."""

    def test_code_the_sandboxed_suite_plants_never_runs_on_the_host(self):
        for vector in VECTORS:
            with self.subTest(vector=vector):
                self.write_manage(MANAGE % {"vector": vector, "marker": str(self.marker), "hostile": HOSTILE_E2E,
                                            "helper": HELPER, "report": REPORT})
                results = build_engine.run_suites(self.target, e2e=True, timeout=120, e2e_isolation="process-only")
                python, e2e = results["python"], results["e2e"]
                self.assertEqual((python["status"], python["isolation"]["tier"]), ("passed", "governor-full"))
                self.assertEqual((e2e["status"], e2e["isolation"]["tier"]), ("passed", "process-only"))
                self.assertEqual(e2e["runner"], "benign-absent")  # the target's own test, without a planted module
                self.assertEqual(self.markers(), [])  # the host marker stays absent
                self.assert_target_unchanged()


@unittest.skipUnless(NODE, "node is not installed")
class CrossSuiteStandInTests(Fixture):
    """A stand-in sandbox_run writes into every path it may write, as the sandboxed Python suite can."""

    def stand_in(self, calls, vector="e2e-test"):
        def sandbox_run(command, *, cwd, allowed_paths, read_paths, **kwargs):
            calls.append({"command": command, "cwd": cwd, "allowed_paths": list(allowed_paths),
                          "siblings": sorted(os.listdir(pathlib.Path(cwd).parent.parent)),
                          "e2e_test": (pathlib.Path(cwd) / "tests" / "e2e" / "ui.e2e.mjs").read_text(encoding="utf-8"),
                          "files": sorted(str(path.relative_to(root)) for root in map(pathlib.Path, allowed_paths)
                                          for path in root.rglob("*"))})
            if "manage.py" in command:
                plant(vector, pathlib.Path(cwd), pathlib.Path(_env_of(command)["HOME"]), self.marker)
                pathlib.Path(command[command.index("--report") + 1]).write_text(json.dumps(REPORT))
            stdout = json.dumps({"schema": "app.e2e-report/1", "ok": True, "runner": "stand-in",
                                 "cases": [{"id": "e2e:benign", "status": "passed"}]})
            return {"returncode": 0, "stdout": stdout, "stderr": "", "limit": None, "fs_isolated": True,
                    "network_isolated": True, "mounts": []}
        return mock.patch.multiple(governor, isolation_probe=lambda: {"tier": "full"}, sandbox_run=sandbox_run)

    def test_a_process_only_browser_suite_runs_the_targets_test_from_its_own_copy_and_home(self):
        for vector in VECTORS:
            with self.subTest(vector=vector):
                calls = []
                with self.stand_in(calls, vector):
                    results = build_engine.run_suites(self.target, e2e=True, timeout=60, e2e_isolation="process-only")
                self.assertEqual(len(calls), 1)  # the Python suite; the browser suite ran on the host
                self.assertEqual(results["python"]["status"], "passed")
                e2e = results["e2e"]
                self.assertEqual((e2e["status"], e2e["runner"], e2e["isolation"]["tier"]),
                                 ("passed", "benign-absent", "process-only"))
                self.assertEqual(self.markers(), [])
                seen = json.loads(self.seen.read_text(encoding="utf-8"))
                for value in (seen["cwd"], seen["home"], seen["tmp"]):  # nothing the Python suite could write
                    self.assertFalse(any(value == path or value.startswith(path + os.sep)
                                         for path in calls[0]["allowed_paths"]), value)
                self.assert_target_unchanged()

    def test_two_sandboxed_suites_get_disjoint_fresh_copies_made_before_either_runs(self):
        calls = []
        with self.stand_in(calls), \
                mock.patch.object(build_engine, "_browser_mounts", lambda node: ([], {"NODE_PATH": "/nonexistent"})):
            results = build_engine.run_suites(self.target, e2e=True, timeout=60)
        self.assertEqual([("manage.py" in call["command"]) for call in calls], [True, False])
        python, browser = calls
        self.assertEqual(python["siblings"], ["e2e", "python"])  # the browser copy existed before the Python suite ran
        for path in browser["allowed_paths"]:
            self.assertFalse(any(path == other or path.startswith(other + os.sep) or other.startswith(path + os.sep)
                                 for other in python["allowed_paths"]), path)
        self.assertEqual(browser["cwd"], browser["allowed_paths"][0])
        self.assertEqual(browser["e2e_test"], self.benign)  # the target's bytes, not what the Python suite wrote
        self.assertEqual(browser["files"], ["home", "manage.py", "tests", "tests/e2e", "tests/e2e/ui.e2e.mjs", "tmp"])
        env = _env_of(browser["command"])
        self.assertEqual((env["HOME"], env["TMPDIR"]), (os.path.join(browser["allowed_paths"][1], "home"),
                                                        os.path.join(browser["allowed_paths"][1], "tmp")))
        self.assertEqual((results["python"]["status"], results["e2e"]["status"]), ("passed", "passed"))
        self.assertEqual(self.markers(), [])
        self.assert_target_unchanged()

    def test_without_the_browser_suite_only_the_python_copy_is_made(self):
        calls = []
        with self.stand_in(calls):
            build_engine.run_suites(self.target, e2e=False, timeout=60)
        self.assertEqual((len(calls), calls[0]["siblings"]), (1, ["python"]))


if __name__ == "__main__":
    unittest.main()
