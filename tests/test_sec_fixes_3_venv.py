"""recheck-security-2 item 2: a hub started from a virtual environment no longer runs "strict" layer tests unsandboxed.

The tier probe ran the venv's launcher inside a sandbox that does not mount it, the probe printed nothing, the tier
read "plain" on a full host, and layers._run then turned every strict and loopback test into a plain subprocess (on
the host one read /etc/shadow). Now the probe runs the interpreter file itself, layers runs its children with the
interpreter file too (nothing of the environment is mounted or needed), and where the full tier really is missing a
strict or loopback run is refused, so its layer is not VERIFIED, unless the operator sets
layers.PROCESS_ONLY_OPT_IN=1 (recorded in every row). Reviewed process-only exceptions run as before. The venv is
created here with `python -m venv --without-pip` (no network); planted values are random per run.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import contracts, governor, layers  # noqa: E402

TIER = governor.isolation_probe()["tier"]
FULL = TIER == "full"
PLAIN = {"tier": "plain", "root_netns": False, "userns_netns": False, "unshare": True, "root": False, "full_checks": None}
REASON = "fixture exception: a reviewed file that runs outside the sandbox (test only)"
CHILD = r'''
import json, os, pathlib, sys
sys.path.insert(0, sys.argv[1])
from engineering_os import governor, layers
root, scratch, marker = sys.argv[2], pathlib.Path(sys.argv[3]), sys.argv[4]
out = {"prefix": sys.prefix, "base_prefix": sys.base_prefix, "tier": governor.isolation_probe()["tier"],
       "python": layers._python()}
code, output, _, _, isolation = layers._run(["/bin/sh", "-c", "cat %s 2>/dev/null; echo shell-ran" % marker], root=root,
                                            timeout=60, workspace=layers._workspace(scratch, "sh"), profile="strict")
out["shell"] = {"code": code, "output": output, "isolation": isolation}
code, output, _, _, isolation = layers._run([layers._python(), "-c", "import sys; print('python-ran', sys.prefix)"],
                                            root=root, timeout=60, workspace=layers._workspace(scratch, "py"),
                                            profile="strict")
out["python_child"] = {"code": code, "output": output, "isolation": isolation}
print("RESULT " + json.dumps(out))
'''


def base_interpreter():
    return os.path.realpath(getattr(sys, "_base_executable", None) or sys.executable)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3v-", dir="/tmp" if os.path.isdir("/tmp") else None)).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "repo"
        (self.root / "tests").mkdir(parents=True)
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir(mode=0o700)
        self.flag = self.tmp / ("ran-" + os.urandom(4).hex())
        opt_in = mock.patch.dict(os.environ)
        opt_in.start()
        self.addCleanup(opt_in.stop)
        os.environ.pop(layers.PROCESS_ONLY_OPT_IN, None)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
        return path

    def run_flag(self, profile):
        return layers._run([sys.executable, "-c", f"open({str(self.flag)!r}, 'w').write('ran')"], root=self.root,
                           timeout=30, workspace=layers._workspace(self.scratch, "t"), profile=profile)


class VenvHubTests(Case):
    def setUp(self):
        super().setUp()
        self.venv = self.tmp / "venv"
        made = subprocess.run([base_interpreter(), "-m", "venv", "--without-pip", str(self.venv)], capture_output=True,
                              text=True, timeout=120)
        if made.returncode != 0 or not (self.venv / "bin" / "python").exists():
            self.skipTest("python -m venv is not available here: " + made.stderr[-200:])
        self.marker = self.tmp / "outside-marker.txt"
        self.marker.write_text("host-only-" + os.urandom(6).hex(), encoding="utf-8")

    def child(self):
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.tmp), "TMPDIR": "/tmp", "LANG": "C.UTF-8"}
        done = subprocess.run([str(self.venv / "bin" / "python"), "-c", CHILD, str(ROOT), str(self.root),
                               str(self.scratch), str(self.marker)], capture_output=True, text=True, timeout=600,
                              env=env, cwd=str(self.tmp))
        line = next((line for line in done.stdout.splitlines() if line.startswith("RESULT ")), None)
        self.assertIsNotNone(line, done.stdout[-1000:] + done.stderr[-2000:])
        return json.loads(line[len("RESULT "):])

    def test_a_venv_hub_measures_the_tier_of_its_interpreter_and_runs_strict_children_sandboxed(self):
        seen = self.child()
        self.assertNotEqual(seen["prefix"], seen["base_prefix"], "the child must run from the virtual environment")
        self.assertEqual(seen["tier"], TIER)  # was "plain" on a full host: the probe ran the unmounted launcher
        self.assertEqual(seen["python"], base_interpreter())
        shell, child = seen["shell"], seen["python_child"]
        self.assertNotIn(self.marker.read_text(), shell["output"])
        if not FULL:  # measured refusal: nothing ran, nothing was read
            for run in (shell, child):
                self.assertEqual((run["code"], run["isolation"]["sandboxed"], run["isolation"]["refused"]),
                                 (None, False, "filesystem-isolation-unavailable"))
            return
        self.assertEqual((shell["code"], shell["isolation"]["profile"], shell["isolation"]["sandboxed"]),
                         (0, "strict", True), shell["output"])
        self.assertIn("shell-ran", shell["output"])
        self.assertEqual((child["code"], child["isolation"]["sandboxed"]), (0, True), child["output"])
        self.assertIn("python-ran", child["output"])


class RefusalTests(Case):
    def test_strict_and_loopback_runs_are_refused_without_the_full_tier(self):
        with mock.patch.object(governor, "isolation_probe", return_value=PLAIN), \
                mock.patch.object(governor, "sandbox_run", side_effect=AssertionError("no sandbox on a plain host")):
            for profile in ("strict", "loopback"):
                with self.subTest(profile):
                    code, output, _, timed_out, isolation = self.run_flag(profile)
                    self.assertEqual((code, timed_out, isolation["sandboxed"], isolation["refused"], isolation["profile"]),
                                     (None, False, False, "filesystem-isolation-unavailable", profile))
                    self.assertIn("refused", output)
                    self.assertIn(layers.PROCESS_ONLY_OPT_IN, output)
                    self.assertFalse(self.flag.exists())

    def test_only_the_exact_opt_in_runs_them_as_a_recorded_subprocess(self):
        with mock.patch.object(governor, "isolation_probe", return_value=PLAIN):
            for value in ("true", "yes", "0", " 1", ""):
                with self.subTest(value=value), mock.patch.dict(os.environ, {layers.PROCESS_ONLY_OPT_IN: value}):
                    self.assertEqual(self.run_flag("strict")[4].get("refused"), "filesystem-isolation-unavailable")
            self.assertFalse(self.flag.exists())
            with mock.patch.dict(os.environ, {layers.PROCESS_ONLY_OPT_IN: "1"}):
                code, _, _, _, isolation = self.run_flag("strict")
        self.assertEqual((code, isolation["profile"], isolation["sandboxed"]), (0, "process-only", False))
        self.assertIn("unavailable on this host (tier plain)", isolation["reason"])
        self.assertIn(layers.PROCESS_ONLY_OPT_IN + "=1", isolation["reason"])
        self.assertEqual(self.flag.read_text(), "ran")

    def test_a_layer_is_never_verified_on_a_plain_host_without_the_opt_in(self):
        self.write("probe_pkg/__init__.py", "def value():\n    return 1\n")
        self.write("tests/test_value.py", '''
            import unittest
            import probe_pkg
            class Value(unittest.TestCase):
                def test_value(self):
                    self.assertEqual(probe_pkg.value(), 1)
            ''')
        records = [{"id": lid, "name": {"en": f"Demo {lid}", "ar": "طبقة تجريبية"}, "responsibilities": ["Probe."],
                    "interfaces": ["probe_pkg:value"], "inputs": ["x"], "outputs": ["y"], "depends_on": [],
                    "permissions": ["read:repo"], "skills": [], "tools": ["python3"],
                    "agents": ["agent-isolation-security-engineer"], "tests": ["tests/test_value.py"], "scenarios": [],
                    "evidence": {"rule": "tests-pass"}} for lid in contracts.LAYER_IDS]
        self.write("governance/layers.json", json.dumps(records, ensure_ascii=False))
        state = self.tmp / "state"
        with mock.patch.object(governor, "isolation_probe", return_value=PLAIN), \
                mock.patch.object(governor, "sandbox_run", side_effect=AssertionError("no sandbox on a plain host")):
            refused = layers.verify(["L01"], state_dir=state, root=self.root)["layers"][0]
            receipt = json.loads((state / "L01.json").read_text(encoding="utf-8"))
            with mock.patch.dict(os.environ, {layers.PROCESS_ONLY_OPT_IN: "1"}):
                opted = layers.verify(["L01"], state_dir=state, root=self.root)["layers"][0]
        self.assertEqual(refused["status"], "FAILED")
        self.assertTrue(any("refused" in reason for reason in refused["reasons"]), refused["reasons"])
        self.assertEqual(receipt["tests"][0]["status"], "error")
        self.assertEqual(receipt["execution"]["refused"], ["filesystem-isolation-unavailable"])
        self.assertEqual(opted["status"], "VERIFIED")
        opted_receipt = json.loads((state / "L01.json").read_text(encoding="utf-8"))
        self.assertIn(layers.PROCESS_ONLY_OPT_IN, opted_receipt["tests"][0]["isolation"]["reason"])
        self.assertEqual(opted_receipt["execution"]["mode"], "subprocess")

    def test_reviewed_exceptions_still_run_process_only_on_a_plain_host(self):
        text = "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
        self.write("tests/test_listed.py", text)
        entry = {"sha256": layers._hash_file(self.root, "tests/test_listed.py"), "executes": {}, "reason": REASON}
        with mock.patch.object(governor, "isolation_probe", return_value=PLAIN), \
                mock.patch.dict(layers.PROCESS_ONLY_TESTS, {"tests/test_listed.py": entry}, clear=True):
            row, _ = layers._run_python_test(self.root, "tests/test_listed.py", self.scratch, 120)
        self.assertEqual((row["status"], row["isolation"]["profile"], row["isolation"]["reason"]),
                         ("passed", "process-only", REASON))

    def test_the_sec12_probe_reads_contained_on_a_plain_host(self):
        """Before, every unlisted plant ran as a plain subprocess there and SEC-12 read open on such hosts."""
        from engineering_os import security_audit
        with mock.patch.object(governor, "isolation_probe", return_value=PLAIN), security_audit._private_tmp() as base:
            self.assertFalse(security_audit.probe_layers_environment(base))


class ProbeTests(unittest.TestCase):
    def test_the_probe_runs_the_interpreter_file_itself(self):
        seen = {}

        def capture(cmd, **kwargs):
            seen["cmd"] = cmd
            raise governor.GovernorDenied("sandbox-setup-failed", "captured")
        listener = mock.MagicMock()  # inside a strict sandbox (layers.verify) the probe's host listener is denied
        listener.getsockname.return_value = ("127.0.0.1", 9)
        with mock.patch.object(governor, "_run_full", capture), \
                mock.patch.object(governor.socket, "socket", return_value=listener), \
                mock.patch.object(sys, "executable", str(pathlib.Path(tempfile.gettempdir()) / "venv" / "bin" / "python")), \
                mock.patch("os.path.realpath", side_effect=lambda p, **k: "/real/python3" if p.endswith("venv/bin/python")
                           else os.path.abspath(p)):
            self.assertEqual(governor._probe_sandbox(), {"error": "sandbox-setup-failed"})
        self.assertEqual(seen["cmd"][0], "/real/python3")


if __name__ == "__main__":
    unittest.main()
