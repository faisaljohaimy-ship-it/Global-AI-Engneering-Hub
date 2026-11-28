"""recheck-security-2 SEC-12 variant: an untracked file named after a standard module can never run inside a layer test.

The reviewer planted sqlite3.py at the repository root (no tracked file changed, every exception pin matched): the
pinned process-only runner put the root first on sys.path, so the planted module ran outside the sandbox in all four
reviewed exceptions of L17, read /etc/shadow, wrote outside the repository, removed itself from sys.modules and L17
still came out VERIFIED. Now the root is last on every runner's sys.path, a pinned run imports standard-library names
from the interpreter's own standard library only, a run with such a file at the root does not start at all, and a run
that had one on its sys.path (a package root a test inserted, tests/ for the ordinary runner) is an error, never a
pass. Planted values are random per run; the "escape" is a marker file outside the repository.
"""
import hashlib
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

FULL = governor.isolation_probe()["tier"] == "full"
REASON = "fixture exception: a reviewed file that must run outside the sandbox (test only)"
# The reviewer's module: it records that it ran, then puts the real standard module in its place so the suite passes.
PLANTED = '''
import os, sys
with open({escape!r}, "a") as handle:
    handle.write("ran %s isolated=%d\\n" % (__name__, sys.flags.isolated))
here = os.path.dirname(os.path.abspath(__file__))
del sys.modules[__name__]
saved = list(sys.path)
sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
import {name} as _real
sys.path[:] = saved
sys.modules[__name__] = _real
'''
USES_COLORSYS = '''
import os, unittest
class Uses(unittest.TestCase):
    def test_standard_module(self):
        import colorsys
        self.assertEqual(colorsys.rgb_to_hsv(0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
'''
# A reviewed test that puts a package root of the repository first on sys.path (as test_p3_cage does with
# swarm/phase3) and only then imports a standard module.
INSERTS_PACKAGE_ROOT = '''
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pkgroot"))
class Inserts(unittest.TestCase):
    def test_standard_module_comes_from_the_standard_library(self):
        import colorsys
        self.assertNotIn("pkgroot", colorsys.__file__)
        self.assertEqual(colorsys.rgb_to_hsv(0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
'''


def digest(text):
    return hashlib.sha256(textwrap.dedent(text).lstrip().encode("utf-8")).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="gaie-sf3-", dir="/tmp" if os.path.isdir("/tmp") else None)).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "repo"
        (self.root / "tests").mkdir(parents=True)
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        self.escape = self.outside / ("escaped-" + os.urandom(4).hex() + ".txt")
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir(mode=0o700)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
        return path

    def plant(self, relative, name="colorsys"):
        return self.write(relative, PLANTED.format(escape=str(self.escape), name=name))

    def run_test(self, test, entries=None):
        with mock.patch.dict(layers.PROCESS_ONLY_TESTS, entries or {}, clear=True):
            row, _ = layers._run_python_test(self.root, test, self.scratch, 300)
        return row

    def pinned(self, test, text):
        return {test: {"sha256": digest(text), "executes": {}, "reason": REASON}}

    def escaped(self):
        return self.escape.read_text() if self.escape.exists() else ""


class RootShadowTests(Case):
    def test_a_pinned_exception_does_not_start_while_the_root_shadows_a_standard_module(self):
        """The reviewer's case: every pin matches, the only change is an untracked module at the root."""
        self.write("tests/test_listed.py", USES_COLORSYS)
        self.plant("colorsys.py")
        row = self.run_test("tests/test_listed.py", self.pinned("tests/test_listed.py", USES_COLORSYS))
        self.assertEqual(self.escaped(), "")
        self.assertEqual((row["status"], row["isolation"]["refused"], row["isolation"]["sandboxed"]),
                         ("error", "standard-module-shadowed", False))
        self.assertEqual(row["isolation"]["exception"]["matched"], True)
        self.assertIn("colorsys.py", row["reason"])
        self.assertIn("not run", row["reason"])

    def test_an_ordinary_test_does_not_start_either_and_every_suffix_counts(self):
        self.write("tests/test_uses.py", USES_COLORSYS)
        for planted in ("colorsys.py", "colorsys.pyc", "colorsys" + sorted(layers._IMPORTABLE, key=len)[-1],
                        "colorsys/__init__.py"):
            with self.subTest(planted):
                self.plant(planted)
                row = self.run_test("tests/test_uses.py")
                self.assertEqual((row["status"], row["isolation"]["refused"]), ("error", "standard-module-shadowed"))
                self.assertIn(planted, row["reason"])
                self.assertEqual(self.escaped(), "")
                target = self.root / planted.split("/")[0]
                shutil.rmtree(target) if target.is_dir() else target.unlink()

    def test_a_layer_with_a_root_shadow_is_never_verified(self):
        self.write("probe_pkg/__init__.py", "def value():\n    return 1\n")
        self.write("tests/test_uses.py", USES_COLORSYS + "    def test_value(self):\n        import probe_pkg\n"
                   "        self.assertEqual(probe_pkg.value(), 1)\n")
        records = [{"id": lid, "name": {"en": f"Demo {lid}", "ar": "طبقة تجريبية"}, "responsibilities": ["Probe."],
                    "interfaces": ["probe_pkg:value"], "inputs": ["x"], "outputs": ["y"], "depends_on": [],
                    "permissions": ["read:repo"], "skills": [], "tools": ["python3"],
                    "agents": ["agent-isolation-security-engineer"], "tests": ["tests/test_uses.py"], "scenarios": [],
                    "evidence": {"rule": "tests-pass"}} for lid in contracts.LAYER_IDS]
        self.write("governance/layers.json", __import__("json").dumps(records, ensure_ascii=False))
        state = self.tmp / "state"
        clean = layers.verify(["L01"], state_dir=state, root=self.root)
        self.assertEqual(clean["layers"][0]["status"], "VERIFIED" if FULL else clean["layers"][0]["status"])
        self.plant("colorsys.py")
        report = layers.verify(["L01"], state_dir=state, root=self.root)
        self.assertEqual(report["layers"][0]["status"], "FAILED")
        reasons = " ".join(report["layers"][0]["reasons"])
        self.assertIn("colorsys.py", reasons)
        self.assertIn("interface probe_pkg:value did not resolve", reasons)
        self.assertEqual(self.escaped(), "")


class PackageRootShadowTests(Case):
    def test_a_pinned_test_imports_the_standard_module_even_after_inserting_a_package_root(self):
        """test_p3_cage puts swarm/phase3 first: a module planted there never runs outside the sandbox, and the run
        is still an error because the shadow was on its sys.path."""
        self.write("tests/test_inserts.py", INSERTS_PACKAGE_ROOT)
        self.plant("pkgroot/colorsys.py")
        row = self.run_test("tests/test_inserts.py", self.pinned("tests/test_inserts.py", INSERTS_PACKAGE_ROOT))
        self.assertEqual(self.escaped(), "", "the planted module ran in the pinned process-only runner")
        self.assertEqual((row["isolation"]["profile"], row["isolation"]["exception"]["matched"]), ("process-only", True))
        self.assertEqual((row["status"], row["ran"], row["failed"], row["errors"]), ("error", 1, 0, 0), row["output_tail"])
        self.assertIn("pkgroot/colorsys.py", row["reason"])
        self.assertIn("on the test's sys.path", row["reason"])

    def test_the_premise_without_the_guard_the_planted_module_runs(self):
        """The same pinned file through the runner without _STANDARD_ONLY: the planted module is what is imported."""
        self.write("tests/test_inserts.py", INSERTS_PACKAGE_ROOT)
        self.plant("pkgroot/colorsys.py")
        unguarded = layers._PINNED_UNITTEST.replace(layers._STANDARD_ONLY, "")
        with mock.patch.object(layers, "_PINNED_UNITTEST", unguarded):
            row = self.run_test("tests/test_inserts.py", self.pinned("tests/test_inserts.py", INSERTS_PACKAGE_ROOT))
        self.assertIn("ran colorsys isolated=1", self.escaped())
        self.assertEqual(row["status"], "error")  # recorded even so: the shadow was on its sys.path

    def test_a_shadow_in_tests_on_the_ordinary_runner_path_is_an_error(self):
        """The ordinary runner puts tests/ first, as discover does; the strict sandbox contains what it does, and the
        module's self-removal from sys.modules no longer hides it from the receipt."""
        self.write("tests/test_uses.py", USES_COLORSYS)
        self.plant("tests/colorsys.py")
        row = self.run_test("tests/test_uses.py")
        self.assertEqual(row["status"], "error")
        if not FULL:  # refused before it starts (sec-fixes-3 item 2), or recorded under the operator's opt-in
            self.assertTrue(row["isolation"].get("refused") or "tests/colorsys.py" in row["reason"], row)
            return
        self.assertIn("tests/colorsys.py", row["reason"])
        self.assertEqual((row["isolation"]["profile"], row["isolation"]["sandboxed"]), ("strict", True))
        self.assertEqual(self.escaped(), "")

    def test_a_file_git_tracks_is_not_a_planted_shadow(self):
        """swarm/phase3/trace.py is a reviewed, tracked module named like a standard one: it is not flagged."""
        git = shutil.which("git")
        if not git:
            self.skipTest("git is not available")
        self.write("tests/test_inserts.py", INSERTS_PACKAGE_ROOT)
        self.write("pkgroot/trace.py", "VALUE = 1\n")
        self.write("pkgroot/token.py", "VALUE = 2\n")
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.tmp), "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run([git, "-c", "core.fsmonitor=false", "init", "-q", str(self.root)], env=env, check=True)
        subprocess.run([git, "-c", "core.fsmonitor=false", "-C", str(self.root), "add", "pkgroot/trace.py"], env=env,
                       check=True)
        self.assertEqual(layers._standard_shadows(self.root, ["pkgroot"]), ["pkgroot/token.py"])
        (self.root / "pkgroot/token.py").unlink()
        self.assertEqual(layers._standard_shadows(self.root, ["pkgroot", "", str(self.root / "tests")]), [])
        row = self.run_test("tests/test_inserts.py", self.pinned("tests/test_inserts.py", INSERTS_PACKAGE_ROOT))
        self.assertEqual(row["status"], "passed", row["output_tail"] + str(row["reason"]))


class AuditProbeTests(unittest.TestCase):
    """The SEC-12 probe now also plants the module at the root, so the audit sees this variant come back."""

    def setUp(self):  # the operator's process-only opt-in would run the unlisted plants unsandboxed on a plain host
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(layers.PROCESS_ONLY_OPT_IN, None)

    def probe(self):
        from engineering_os import security_audit
        with security_audit._private_tmp() as base:
            return security_audit.probe_layers_environment(base)

    def test_the_probe_reads_open_for_the_runner_that_put_the_root_first(self):
        old = layers._PINNED_UNITTEST.replace(layers._STANDARD_ONLY, "").replace("sys.path.append(ROOT)",
                                                                                 "sys.path.insert(0, ROOT)")
        with mock.patch.object(layers, "_PINNED_UNITTEST", old), mock.patch.object(layers, "_standard_shadows",
                                                                                   return_value=[]):
            self.assertTrue(self.probe())
        self.assertFalse(self.probe())  # without the full tier the unlisted plants are refused (sec-fixes-3 item 2)

    def test_either_wall_alone_keeps_the_root_plant_contained(self):
        """No pre-run refusal: the guard and the appended root hold; no guard: the pre-run refusal holds."""
        unguarded = layers._PINNED_UNITTEST.replace(layers._STANDARD_ONLY, "").replace("sys.path.append(ROOT)",
                                                                                       "sys.path.insert(0, ROOT)")
        with mock.patch.object(layers, "_standard_shadows", return_value=[]):
            self.assertFalse(self.probe())
        with mock.patch.object(layers, "_PINNED_UNITTEST", unguarded):
            self.assertFalse(self.probe())


class NamingTests(Case):
    def test_what_counts_as_importable_under_a_standard_name(self):
        for name in ("json.py", "struct.pyc", "zlib" + sorted(layers._IMPORTABLE, key=len)[-1], "sqlite3/__init__.py",
                     "notstandard.py", "json.py.bak", "sqlite3_extra.py", "email/readme.txt", "html/x.py"):
            self.write(name, "")
        found = sorted(os.path.relpath(p, self.root) for p in layers._standard_named(str(self.root)))
        self.assertEqual(found, sorted(["json.py", "struct.pyc", "zlib" + sorted(layers._IMPORTABLE, key=len)[-1],
                                        "sqlite3/__init__.py"]))  # email/ and html/ are namespace directories only
        self.assertEqual(layers._standard_shadows(self.root, ["/usr", "../outside"]), [])

    def test_the_runners_put_the_root_last(self):
        for program in (layers._UNITTEST, layers._PINNED_UNITTEST, layers._PROBE):
            self.assertIn("sys.path.append(ROOT)", program)
            self.assertNotIn("sys.path.insert(0, ROOT)", program)
        self.assertIn(layers._STANDARD_ONLY, layers._PINNED_UNITTEST)
        self.assertNotIn(layers._STANDARD_ONLY, layers._UNITTEST)


class NestedVerifyTests(unittest.TestCase):
    """recheck-security-3 L1: tests/test_layers.py runs layers.verify itself. Inside the layer sandbox its inner tier is
    plain, so since strict runs are refused there (sec-fixes-3 item 2) its nested runs could only fail and L01/L20 read
    FAILED. It is a reviewed process-only exception like the other tests whose subject builds a governor sandbox."""

    WORDS = {13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen", 17: "seventeen", 18: "eighteen",
             19: "nineteen", 20: "twenty"}

    def test_the_layers_test_runs_process_only_while_its_pin_matches(self):
        profile, reason, exception = layers._profile(ROOT, "tests/test_layers.py")
        self.assertEqual(profile, "process-only", exception and exception["changed"])
        self.assertIn("namespaces cannot be nested", reason)

    def test_an_edited_layers_test_runs_strict(self):
        entry = dict(layers.PROCESS_ONLY_TESTS["tests/test_layers.py"], sha256="0" * 64)
        with mock.patch.dict(layers.PROCESS_ONLY_TESTS, {"tests/test_layers.py": entry}):
            profile, reason, _ = layers._profile(ROOT, "tests/test_layers.py")
        self.assertEqual(profile, "strict")
        self.assertIn("differs from its review", reason)

    def test_the_security_text_counts_the_exception_list(self):
        text = (ROOT / "docs/specs/gaie-20-layers/ENTERPRISE_SECURITY.md").read_text(encoding="utf-8")
        word = self.WORDS[len(layers.PROCESS_ONLY_TESTS)]
        self.assertIn(f"the {word} measured `layers.PROCESS_ONLY_TESTS` files", text)
        self.assertIn(f"`layers.PROCESS_ONLY_TESTS` ({word} files whose", text)


class BootstrapTests(unittest.TestCase):
    """recheck-security-3 L3: pid 1 of every governor sandbox starts as `python -I -B -S -c governor._BOOT ROOT spec`.
    It put ROOT first on sys.path, so an untracked struct.py at the repository root ran during the bootstrap (governor
    imports ctypes) before pivot_root, with the host filesystem still visible. ROOT is now appended."""

    def boot(self, program):
        with tempfile.TemporaryDirectory(dir="/tmp") as base:
            root = pathlib.Path(base) / "root"
            (root / "engineering_os").mkdir(parents=True)
            (root / "engineering_os" / "__init__.py").write_text("", encoding="utf-8")
            (root / "engineering_os" / "governor.py").write_text(
                "def _sandbox_init(raw):\n    import ctypes, struct\n    print('booted', raw, struct.calcsize('i'))\n",
                encoding="utf-8")
            marker = pathlib.Path(base) / "outside.txt"
            (root / "struct.py").write_text(f"open({str(marker)!r}, 'w').write('planted struct ran')\n"
                                            "from _struct import *\n", encoding="utf-8")
            run = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", program, str(root), "{}"], cwd="/",
                                 capture_output=True, text=True, timeout=60)
            return run, marker.exists()

    def test_the_bootstrap_never_imports_a_root_module_in_place_of_a_standard_one(self):
        run, ran = self.boot(governor._BOOT)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("booted {}", run.stdout)
        self.assertFalse(ran)
        self.assertIn("sys.path.append(sys.argv[1])", governor._BOOT)

    def test_the_old_bootstrap_ran_the_planted_module(self):
        run, ran = self.boot(governor._BOOT.replace("sys.path.append(sys.argv[1])", "sys.path.insert(0,sys.argv[1])"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(ran)


if __name__ == "__main__":
    unittest.main()
