"""Acceptance boundaries for staging and source identity; never installs services."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "tools"))
import install
import source_guard

SOURCE = Path(os.environ.get("F1_SOURCE", str(KIT.parent / "source")))


class InstallTests(unittest.TestCase):
    def test_exact_pinned_checkout_is_verified_without_mutation(self):
        result = source_guard.check_source(SOURCE, checkout=True)
        self.assertEqual(result["observed_git_commit"], source_guard.PIN)
        self.assertGreater(result["files_checked"], 7)

    def test_changed_runtime_bytes_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "hub"
            pins = json.loads((KIT / "reference/runtime-pins.json").read_text())
            for name in pins["files"]:
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(SOURCE / name, path)
            (target / "engineering_os/runtime.py").write_text("raise RuntimeError('tamper')")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                source_guard.check_source(target)

    def test_staging_installs_only_beneath_fresh_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory) / "stage"
            stage.mkdir()
            output = install.make_layout(stage, {"expected_commit": source_guard.PIN})
            self.assertEqual(output, stage / "opt/f1/ops")
            self.assertEqual((stage / "etc/systemd/system/f1-runtime.service").read_bytes(),
                             (KIT / "systemd/f1-runtime.service").read_bytes())
            record = json.loads((output / "installation.json").read_text())
            self.assertEqual(record["host_acceptance"], "NOT_RUN")
            with self.assertRaisesRegex(ValueError, "already exists"):
                install.make_layout(stage, {})

    def test_staging_preserves_existing_unit(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            unit = stage / "etc/systemd/system/f1-runtime.service"
            unit.parent.mkdir(parents=True)
            unit.write_text("existing-owner-content")
            with self.assertRaisesRegex(ValueError, "unit already exists"):
                install.make_layout(stage, {})
            self.assertEqual(unit.read_text(), "existing-owner-content")
            self.assertFalse((stage / "opt/f1/ops").exists())

    def test_start_requires_explicit_apply(self):
        result = subprocess.run([sys.executable, "-B", str(KIT / "tools/install.py"), "--start"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--start requires --apply", result.stderr)

    def test_fetch_preserves_existing_destination_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "keep"
            marker.write_text("preserved")
            result = subprocess.run(["bash", str(KIT / "tools/fetch-source.sh"), directory],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(marker.read_text(), "preserved")


if __name__ == "__main__":
    unittest.main()
