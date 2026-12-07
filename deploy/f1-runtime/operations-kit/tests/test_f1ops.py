"""Acceptance tests for the standalone private F1 operations helper.

Run: F1_SOURCE=/path/to/pinned/hub python3 -m unittest discover -s tests -p test_f1ops.py -v
The source checkout is read only. All databases and copied fixtures are temporary.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "f1ops.py"
if not HELPER.exists():
    HELPER = ROOT / "tools" / "f1ops.py"
spec = importlib.util.spec_from_file_location("f1ops", HELPER)
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)
SOURCE = Path(os.environ.get("F1_SOURCE", str(ROOT.parent / "source")))
if not (SOURCE / "engineering_os" / "runtime.py").is_file():
    raise RuntimeError("Set F1_SOURCE to the reviewed F1 0.2.3 checkout")
sys.path.insert(0, str(SOURCE))
from engineering_os.runtime import Runtime, run_worker


class OperationsAcceptance(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="f1-ops-acceptance-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.state = self.root / "state"
        self.rt = Runtime(self.state)
        self.addCleanup(self.rt.close)
        self.rt.enqueue("noop", {"private": "NEVER_PRINT_TASK_BODY"}, task_id="case-one")

    def copy_source(self):
        target = self.root / "source"
        (target / "engineering_os").mkdir(parents=True)
        for relative in ops.PINNED_FILES:
            shutil.copyfile(SOURCE / relative, target / relative)
        return target

    def capture(self):
        path = self.root / "status.json"
        value = ops.snapshot(SOURCE, self.state, path)
        return path, value

    def test_snapshot_calls_real_runtime_and_preserves_its_status(self):
        path, value = self.capture()
        self.assertEqual(value["runtime"]["tasks"]["queued"], 1)
        self.assertEqual(value["runtime"]["source"]["version"], "0.2.3")
        self.assertEqual(value["source_verification"]["observed_git_sha"], ops.PIN)
        self.assertNotIn("NEVER_PRINT_TASK_BODY", path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_core_pins_allow_unknown_git_identity_without_inventing_sha(self):
        copied = self.copy_source()
        identity = ops.verify_source(copied)
        self.assertIsNone(identity["observed_git_sha"])
        self.assertTrue(identity["core_hashes_verified"])
        self.assertEqual(identity["expected_commit"], ops.PIN)

    def test_source_tamper_is_rejected_before_runtime_execution(self):
        copied = self.copy_source()
        with (copied / "engineering_os/runtime.py").open("a") as stream:
            stream.write("\nraise RuntimeError('must not execute')\n")
        with self.assertRaisesRegex(ops.Refused, "differs"):
            ops.snapshot(copied, self.state, self.root / "status.json")
        self.assertFalse((self.root / "status.json").exists())

    def test_online_backup_includes_committed_wal_without_uncommitted_update(self):
        writer = sqlite3.connect(self.state / "runtime.db", isolation_level=None)
        self.addCleanup(writer.close)
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE tasks SET state='done' WHERE id='case-one'")
        directory = self.root / "backup"
        manifest = ops.backup(self.state, directory, SOURCE)
        self.assertEqual(manifest["tasks"]["queued"], 1)
        self.assertEqual(manifest["tasks"]["done"], 0)
        writer.execute("ROLLBACK")
        with sqlite3.connect(directory / "runtime.db") as copied:
            self.assertIn("NEVER_PRINT_TASK_BODY", copied.execute("SELECT payload FROM tasks").fetchone()[0])
        self.assertEqual(manifest["observed_runtime_version"], "0.2.3")
        self.assertEqual(set(p.name for p in directory.iterdir()), {"manifest.json", "runtime.db"})
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual((directory / "runtime.db").stat().st_mode & 0o777, 0o600)

    def test_corrupt_backup_is_rejected_and_restore_creates_nothing(self):
        directory = self.root / "backup"
        ops.backup(self.state, directory)
        with (directory / "runtime.db").open("r+b") as stream:
            stream.seek(20)
            stream.write(b"CORRUPTION")
        with self.assertRaisesRegex(ops.Refused, "hash or size mismatch"):
            ops.restore(directory, self.root / "restored")
        self.assertFalse((self.root / "restored").exists())

    def test_restore_is_byte_identical_and_new_private_state_only(self):
        directory = self.root / "backup"
        manifest = ops.backup(self.state, directory)
        destination = self.root / "restored"
        result = ops.restore(directory, destination)
        self.assertFalse(result["service_started"])
        self.assertEqual(ops.sha256(destination / "runtime.db"), manifest["database"]["sha256"])
        self.assertEqual(destination.stat().st_mode & 0o777, 0o700)
        self.assertEqual((destination / "runtime.db").stat().st_mode & 0o777, 0o600)
        restored = Runtime(destination)
        try:
            self.assertEqual(restored.task("case-one")["state"], "queued")
        finally:
            restored.close()

    def test_restore_refuses_existing_live_and_empty_directories(self):
        directory = self.root / "backup"
        ops.backup(self.state, directory)
        before = self.rt.task("case-one")
        with self.assertRaisesRegex(ops.Refused, "already exists"):
            ops.restore(directory, self.state)
        empty = self.root / "empty"
        empty.mkdir(mode=0o700)
        with self.assertRaisesRegex(ops.Refused, "already exists"):
            ops.restore(directory, empty)
        self.assertEqual(self.rt.task("case-one"), before)

    def test_restored_pending_task_executes_without_mutating_original(self):
        directory = self.root / "backup"
        ops.backup(self.state, directory)
        destination = self.root / "restored"
        ops.restore(directory, destination)
        finished = run_worker(destination, "restore-acceptance", max_tasks=1)
        self.assertEqual(finished, 1)
        restored = Runtime(destination)
        try:
            self.assertEqual(restored.task("case-one")["state"], "done")
        finally:
            restored.close()
        self.assertEqual(self.rt.task("case-one")["state"], "queued")

    def test_manifest_path_traversal_and_unexpected_files_are_refused(self):
        directory = self.root / "backup"
        manifest = ops.backup(self.state, directory)
        manifest["database"]["name"] = "../runtime.db"
        ops.write_json(directory / "manifest.json", manifest)
        with self.assertRaisesRegex(ops.Refused, "runtime.db only"):
            ops.verify_backup(directory)
        manifest["database"]["name"] = "runtime.db"
        ops.write_json(directory / "manifest.json", manifest)
        (directory / "unexpected.txt").write_text("not allowed")
        with self.assertRaisesRegex(ops.Refused, "unexpected files"):
            ops.verify_backup(directory)

    def test_symlinks_are_refused_for_state_backup_and_output(self):
        link = self.root / "state-link"
        link.symlink_to(self.state, target_is_directory=True)
        with self.assertRaisesRegex(ops.Refused, "symlink"):
            ops.backup(link, self.root / "backup")
        real = self.root / "untouched.txt"
        real.write_text("unchanged")
        out = self.root / "snapshot-link.json"
        out.symlink_to(real)
        with self.assertRaisesRegex(ops.Refused, "symlink"):
            ops.atomic_private_write(out, "changed")
        self.assertEqual(real.read_text(), "unchanged")

    def test_nonprivate_state_is_refused(self):
        self.state.chmod(0o755)
        try:
            with self.assertRaisesRegex(ops.Refused, "0700"):
                ops.backup(self.state, self.root / "backup")
        finally:
            self.state.chmod(0o700)

    def test_offline_dashboard_neutralizes_script_markup(self):
        path, value = self.capture()
        attack = '</script><script>alert("private")</script>'
        value["runtime"]["source"]["version"] = attack
        ops.write_json(path, value)
        output = self.root / "dashboard.html"
        result = ops.dashboard(path, output)
        self.assertEqual(result["mode"], "offline snapshot; no network listener")
        html = output.read_text()
        self.assertNotIn(attack, html)
        self.assertNotIn(".innerHTML", html)
        embedded = re.search(r'<script id="initial-data" type="application/json">(.*?)</script>', html, re.S).group(1)
        self.assertEqual(json.loads(embedded)["runtime"]["source"]["version"], attack)
        self.assertIn("textContent", html)
        self.assertIn("STALE", html)

    def test_stale_future_missing_and_invalid_timestamps_are_explicit(self):
        path, value = self.capture()
        value["runtime"]["measured_at"] = 1000
        self.assertTrue(ops.snapshot_freshness(value, now=2000)["stale"])
        self.assertTrue(ops.snapshot_freshness(value, now=900)["clock_ahead"])
        value["runtime"]["measured_at"] = float("nan")
        with self.assertRaisesRegex(ops.Refused, "timestamp"):
            ops.snapshot_freshness(value)
        del value["runtime"]["measured_at"]
        with self.assertRaisesRegex(ops.Refused, "timestamp"):
            ops.snapshot_freshness(value)
        with self.assertRaises(FileNotFoundError):
            ops.dashboard(self.root / "missing.json", self.root / "panel.html")

    def test_backup_without_source_records_unknown_observed_version(self):
        manifest = ops.backup(self.state, self.root / "backup")
        self.assertEqual(manifest["expected_runtime_version"], "0.2.3")
        self.assertIsNone(manifest["observed_runtime_version"])
        self.assertIsNone(manifest["source_verification"])

    def test_scheduled_backup_enforces_capacity_without_deleting_prior_backups(self):
        parent = self.root / "scheduled"
        parent.mkdir(mode=0o700)
        first = ops.scheduled_backup(self.state, parent, SOURCE, keep=2)
        second = ops.scheduled_backup(self.state, parent, SOURCE, keep=2)
        before = {path.name: ops.sha256(path / "runtime.db") for path in parent.iterdir() if path.is_dir()}
        with self.assertRaisesRegex(ops.Refused, "capacity 2 reached"):
            ops.scheduled_backup(self.state, parent, SOURCE, keep=2)
        after = {path.name: ops.sha256(path / "runtime.db") for path in parent.iterdir() if path.is_dir()}
        self.assertEqual(before, after)
        self.assertEqual(second["reserved_slots"], 2)
        self.assertFalse(first["automatic_deletion"])
        manifest = ops.verify_backup(Path(first["created"]))
        self.assertEqual(manifest["scheduler"]["directory_name"], Path(first["created"]).name)

    def test_scheduled_backup_preserves_manual_symlink_malformed_and_unknown_entries(self):
        parent = self.root / "scheduled"
        parent.mkdir(mode=0o700)
        manual = parent / "my-manual-backup"
        ops.backup(self.state, manual)
        manual_hash = ops.sha256(manual / "runtime.db")
        unknown = parent / "important.txt"
        unknown.write_text("keep this")
        link = parent / "external-link"
        link.symlink_to(self.state, target_is_directory=True)
        incomplete = parent / "scheduled-20260101T120000000000Z-a1b2c3d4"
        incomplete.mkdir(mode=0o700)
        (incomplete / "manifest.json").write_text("broken incomplete backup")
        result = ops.scheduled_backup(self.state, parent, SOURCE, keep=2)
        self.assertEqual(result["reserved_slots"], 2)
        self.assertEqual(ops.sha256(manual / "runtime.db"), manual_hash)
        self.assertEqual(unknown.read_text(), "keep this")
        self.assertTrue(link.is_symlink())
        self.assertEqual((incomplete / "manifest.json").read_text(), "broken incomplete backup")
        self.assertEqual(len(result["warnings"]), 4)
        with self.assertRaisesRegex(ops.Refused, "capacity 2 reached"):
            ops.scheduled_backup(self.state, parent, SOURCE, keep=2)

    def test_concurrent_scheduled_runs_never_exceed_slot_limit(self):
        parent = self.root / "scheduled"
        parent.mkdir(mode=0o700)
        command = [sys.executable, "-B", str(HELPER), "scheduled-backup", "--source", str(SOURCE),
                   "--state-dir", str(self.state), "--directory", str(parent), "--keep", "1"]
        processes = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        results = [process.communicate(timeout=15) for process in processes]
        self.assertEqual(sorted(process.returncode for process in processes), [0, 2])
        slots = [path for path in parent.iterdir() if ops.SCHEDULED_NAME.fullmatch(path.name)]
        self.assertEqual(len(slots), 1)
        ops.verify_backup(slots[0])
        self.assertTrue(any("capacity" in error or "in progress" in error for output, error in results))

    def test_scheduled_backup_rejects_nested_parent_and_bad_limits(self):
        parent = self.state / "backups"
        parent.mkdir(mode=0o700)
        with self.assertRaisesRegex(ops.Refused, "outside the live state"):
            ops.scheduled_backup(self.state, parent, SOURCE)
        for limit in (0, 32, True):
            with self.assertRaisesRegex(ops.Refused, "between 1 and 31"):
                ops.scheduled_backup(self.state, self.root, SOURCE, keep=limit)


if __name__ == "__main__":
    unittest.main()
