"""recheck-remote NEW-2: a filter driver with an empty or absent name is a filter program too.

sdk.engineering_sdk.FILTER_SETTING needed a non-empty driver name (filter\\..+\\.clean), but Git 2.43 also builds
a filter driver from `[filter ""]` (key filter..clean) and selects it with the attribute `filter=` (empty value)
in .git/info/attributes. checkout_guard passed such a checkout, and the release engine's eligibility ran its
CLEAN_STATUS `git status`, which piped a stat-dirty tracked file through the planted program and still said
ELIGIBLE. The pattern now takes an empty or absent driver name, so checkout_guard and the engine refuse before
any `status`. Each planted case first shows that plain `git status` runs the program, so a pass is not an inert
fixture; a checkout with no filter config stays eligible. SYNTHETIC repositories in a temporary directory; no
network. The file is made stat-dirty by setting its mtime explicitly, never by waiting.
"""
import copy
import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import release_engine as engine  # noqa: E402
from sdk import engineering_sdk as sdk  # noqa: E402

FILTERS = "filter programs"
# header, key prefix, attribute line: the reviewer's empty driver, its smudge/process siblings and [filter].
PLANTS = {
    "empty driver name, clean": ('[filter ""]', "clean", "* filter="),
    "empty driver name, process": ('[filter ""]', "process", "* filter="),
    "empty driver name, smudge and clean": ('[filter ""]', "smudge", "* filter="),
    "empty driver name, upper case": ('[FILTER ""]', "CLEAN", "* filter="),
}
# The parent's pattern: a driver name of at least one character.
NAMED_ONLY = re.compile(r"filter\..+\.(?:clean|smudge|process)", re.I)


def fixture():
    name = "gaie_release_scenario_g_fixture"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "tests/fixtures/release/scenario_g.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


F = fixture()


class EmptyFilterDriver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = pathlib.Path(tempfile.mkdtemp(prefix="rf2f-", dir="/tmp" if os.path.isdir("/tmp") else None))
        cls.addClassCleanup(shutil.rmtree, cls.scratch, ignore_errors=True)
        cls.template = F.build(cls.scratch / "t")
        cls.count = 0

    def checkout(self):
        type(self).count += 1
        here = self.scratch / f"c{self.count}"
        here.mkdir()
        f = F.copy_fixture(self.template, here)
        F.fixture_git(f["repo"], "update-index", "-q", "--refresh")
        f["log"] = here / "ran.log"
        f["program"] = here / "planted.sh"
        f["program"].write_text(f"#!/bin/sh\necho ran >> '{f['log']}'\ncat\n")
        f["program"].chmod(0o755)
        f["here"] = here
        return f

    def stat_dirty(self, f):
        """Content unchanged, mtime moved: `git status` re-reads the file, through a filter if one applies."""
        tracked = next(path for path in sorted(f["repo"].rglob("*")) if path.is_file() and ".git" not in path.parts)
        moved = tracked.stat().st_mtime + 3600
        os.utime(tracked, (moved, moved))

    def plant(self, f, header, key, attribute):
        repo = f["repo"]
        program = f"{f['program']}" if key.lower() != "process" else f"{f['program']} --process"
        lines = f"{header}\n\t{key} = {program}\n"
        if key.lower() == "smudge":
            lines += f"\tclean = {f['program']}\n"
        with open(repo / ".git/config", "a") as config:
            config.write(lines)
        (repo / ".git/info").mkdir(exist_ok=True)
        (repo / ".git/info/attributes").write_text(attribute + "\n")
        self.stat_dirty(f)

    def payload(self, f):
        return {"root": str(f["repo"]), "profile": copy.deepcopy(F.PROFILE), **F.inputs(f, commit=f["tested"])}

    def plain_status(self, f):
        env = {"PATH": os.defpath, "HOME": str(f["here"]), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "LC_ALL": "C"}
        subprocess.run(["git", "-C", str(f["repo"]), "status", "--porcelain"], capture_output=True, env=env,
                       stdin=subprocess.DEVNULL, timeout=60)

    def test_an_empty_driver_name_is_refused_before_any_status_runs(self):
        for label, (header, key, attribute) in PLANTS.items():
            with self.subTest(form=label):
                f = self.checkout()
                self.plant(f, header, key, attribute)
                keys = sdk._keys(sdk.git(f["repo"], "config", "--list", "--show-scope", "-z"), {"local"})
                self.assertTrue(any(name.lower().startswith("filter..") for name in keys), keys)
                with self.assertRaisesRegex(ValueError, FILTERS):
                    sdk.checkout_guard(f["repo"])
                result = engine.engine("eligibility", self.payload(f), {})
                self.assertEqual(result["decision"], "REFUSED")
                self.assertEqual([row["code"] for row in result["refusals"]], ["checkout-unsafe"])
                self.assertFalse(f["log"].exists(), "the planted filter program never runs")
                with self.assertRaisesRegex(engine.ReleaseError, FILTERS):
                    engine._git(f["repo"], "rev-parse", "HEAD")  # the per-call layer refuses on its own
                self.plain_status(f)
                self.assertTrue(f["log"].exists(), "control: plain `git status` runs the planted program")

    def test_the_parent_pattern_let_the_empty_driver_run(self):
        """Premise (the reviewer's PoC empty_filter_engine.py): with the named-only pattern checkout_guard passes,
        eligibility says ELIGIBLE and its `git status` has run the planted clean program."""
        f = self.checkout()
        self.plant(f, *PLANTS["empty driver name, clean"])
        with mock.patch.object(sdk, "FILTER_SETTING", NAMED_ONLY):
            self.assertIsNone(sdk.checkout_guard(f["repo"]))
            result = engine.engine("eligibility", self.payload(f), {})
        self.assertEqual((result["decision"], result["refusals"]), ("ELIGIBLE", []))
        self.assertTrue(f["log"].exists())

    def test_a_named_driver_stays_refused(self):
        f = self.checkout()
        self.plant(f, '[filter "x"]', "clean", "* filter=x")
        with self.assertRaisesRegex(ValueError, FILTERS):
            sdk.checkout_guard(f["repo"])
        result = engine.engine("eligibility", self.payload(f), {})
        self.assertEqual([row["code"] for row in result["refusals"]], ["checkout-unsafe"])
        self.assertFalse(f["log"].exists())

    def test_a_checkout_with_no_filter_config_is_still_eligible(self):
        f = self.checkout()
        self.stat_dirty(f)
        self.assertIsNone(sdk.checkout_guard(f["repo"]))
        result = engine.engine("eligibility", self.payload(f), {})
        self.assertEqual((result["decision"], result["refusals"]), ("ELIGIBLE", []))

    def test_the_pattern_matches_every_driver_name_and_not_look_alikes(self):
        for key in ("filter..clean", "filter..smudge", "filter..process", "filter.clean", "filter.process",
                    "FILTER..CLEAN", "filter.x.clean", "filter.lfs.smudge", "filter.a.b.process", "filter.x\ny.clean"):
            with self.subTest(key=key):
                self.assertTrue(sdk.FILTER_SETTING.fullmatch(key))
        for key in ("filter.x.required", "filter..required", "filter.cleanx", "filter.x.clean.y", "filters.x.clean",
                    "xfilter.x.clean", "core.clean", "filter", "filter."):
            with self.subTest(key=key):
                self.assertIsNone(sdk.FILTER_SETTING.fullmatch(key))
        self.assertIsNone(NAMED_ONLY.fullmatch("filter..clean"), "premise: the parent pattern missed the empty name")


if __name__ == "__main__":
    unittest.main()
