"""Exercise local changed-file test planning with a disposable checkout."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import plan_changed_tests as planner


class ChangedTestPlanTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        subprocess.run(["git", "init", "-q", "--template="], cwd=self.root, check=True)
        self.write("engineering_os/core.py", "VALUE = 1\n")
        self.write("engineering_os/service.py", "from .core import VALUE\n")
        self.write("tests/test_service.py", "from engineering_os import service\n")
        self.write("tests/test_registered.py", "")
        self.write("tests/test_unrelated.py", "")
        self.write("governance/layers.json", json.dumps([{
            "interfaces": ["engineering_os.core:VALUE"], "tests": ["tests/test_registered.py"],
        }]))
        subprocess.run(["git", *planner.GIT_HARDENING, "add", "--all"], cwd=self.root, check=True)
        subprocess.run(
            ["git", *planner.GIT_HARDENING, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Fixture"], cwd=self.root, check=True
        )

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def test_selects_transitive_and_registered_tests(self):
        self.assertEqual(planner.plan(self.root, "HEAD")["mode"], "none")
        self.write("engineering_os/core.py", "VALUE = 2\n")
        result = planner.plan(self.root, "HEAD")
        self.assertEqual(result["mode"], "selected")
        self.assertEqual(result["python_test_modules"], 3)
        self.assertEqual(result["selected_test_modules"], ["tests.test_registered", "tests.test_service"])

    def test_selects_staged_changes_when_the_working_copy_matches_base(self):
        path = "engineering_os/core.py"
        self.write(path, "VALUE = 2\n")
        subprocess.run(["git", *planner.GIT_HARDENING, "add", "--", path], cwd=self.root, check=True)
        self.write(path, "VALUE = 1\n")

        result = planner.plan(self.root, "HEAD")

        self.assertEqual(result["mode"], "selected")
        self.assertEqual(result["changed"], [path])
        self.assertEqual(result["selected_test_modules"], ["tests.test_registered", "tests.test_service"])

    def test_selects_a_new_untracked_test(self):
        self.write("tests/test_new.py", "")
        result = planner.plan(self.root, "HEAD")
        self.assertEqual(result["changed"], ["tests/test_new.py"])
        self.assertEqual(result["selected_test_modules"], ["tests.test_new"])

    def test_falls_back_when_edits_are_outside_the_index(self):
        self.write("governance/policy.json", "{}\n")
        result = planner.plan(self.root, "HEAD")
        self.assertEqual(result["mode"], "full")
        self.assertEqual(result["python_arguments"], planner.FULL_COMMAND)

    def test_falls_back_when_the_graph_is_incomplete(self):
        self.write("engineering_os/unused.py", "VALUE = 1\n")
        self.assertEqual(planner.plan(self.root, "HEAD")["mode"], "full")
        self.write("engineering_os/unused.py", "def\n")
        self.assertIn("static test index unavailable", planner.plan(self.root, "HEAD")["reason"])


if __name__ == "__main__":
    unittest.main()
