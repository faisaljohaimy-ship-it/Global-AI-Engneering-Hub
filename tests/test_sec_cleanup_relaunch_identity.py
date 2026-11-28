"""sec-cleanup item 3 (recheck-isolation-2 item 2, new issue): a relaunch is bound to a launch identity that a
delete and re-create at the same path changes.

Before: the launch record bound (device, inode) only. ext4 hands the inode number of a deleted directory to the
next one created, so `rmtree <workspace>; mkdir <workspace>` gave a never-launched directory the recorded
identity and `hub.py workspace-run --relaunch` ran there: the reviewer's V3 and SP/work/sec-cleanup/poc2/
i2_v3_reuse.py both appended a key to a planted authorized_keys (item3-v3-before.txt; inode reused on the first
try). Now each fresh launch also records the root's inode generation (FS_IOC_GETVERSION) and birth time (statx)
under "identities", a relaunch must match them, and it is refused where the filesystem reports neither.
The sandbox is a stand-in here (governor.sandbox_run mocked): these tests check the binding, not the isolation.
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

from engineering_os import governor, workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError, WorkspaceSupervisor  # noqa: E402

ISOLATED = {"returncode": 0, "stdout": "", "stderr": "", "limit": None, "fs_isolated": True, "network_isolated": True}


def no_generation():
    return mock.patch.object(workspace_policy.fcntl, "ioctl", side_effect=OSError(25, "Inappropriate ioctl"))


def no_birth_time():
    return mock.patch.object(workspace_policy, "_birth_ns", return_value=None)


class RelaunchIdentityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="gaie-sci-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, folder, True)
        self.base = pathlib.Path(os.path.realpath(folder))
        os.chmod(self.base, 0o700)
        self.build = self.private("build")
        self.assignments = {"builder": {"path": str(self.build), "intent": "build"}}
        self.state = self.base / "assignments.json.launches"
        info = self.build.stat()
        identity = workspace_policy._recreation_identity(self.build, (info.st_dev, info.st_ino))
        self.reported = identity["generation"] is not None or identity["birth_ns"] is not None

    def need_identity(self):
        if not self.reported:
            self.skipTest("this filesystem reports neither identity; the refusal test covers it")

    def private(self, name):
        path = self.base / name
        path.mkdir(mode=0o700)
        os.chmod(path, 0o700)
        return path

    def launch(self, *, relaunch=False):
        supervisor = WorkspaceSupervisor(self.assignments, selected="builder", relaunch=relaunch, state=self.state)
        with mock.patch.object(governor, "sandbox_run", return_value=dict(ISOLATED)) as sandbox:
            supervisor.run("builder", ["/bin/true"], timeout=5)
        sandbox.assert_called_once()

    def refused(self, message):
        with mock.patch.object(governor, "sandbox_run") as sandbox, self.assertRaisesRegex(WorkspacePolicyError, message):
            self.launch(relaunch=True)
        sandbox.assert_not_called()

    def recreate(self):
        """Delete the workspace and make a new one at the same path, filled like a private directory."""
        shutil.rmtree(self.build)
        self.private("build")
        (self.build / "authorized_keys").write_text("ssh-ed25519 AAAA operator\n", encoding="utf-8")
        os.chmod(self.build / "authorized_keys", 0o600)

    def document(self):
        return json.loads(self.state.read_text(encoding="utf-8"))

    def write(self, document):
        self.state.write_text(json.dumps(document), encoding="utf-8")
        os.chmod(self.state, 0o600)

    def test_a_fresh_launch_records_the_recreation_identity_and_a_relaunch_matches_it(self):
        self.launch()
        identity = self.document()["identities"]["builder"]
        self.assertEqual(set(identity), {"generation", "birth_ns"})
        if identity["generation"] is None and identity["birth_ns"] is None:
            raise unittest.SkipTest("this filesystem reports neither identity; see the refusal test below")
        (self.build / "work.txt").write_text("own work", encoding="utf-8")
        self.launch(relaunch=True)  # the same directory, its own work: accepted
        self.assertEqual(self.document()["identities"]["builder"], identity)  # a relaunch keeps the record

    def test_a_recreated_directory_that_reuses_the_inode_number_is_refused(self):
        self.need_identity()
        self.launch()
        self.recreate()
        info = self.build.stat()
        document = self.document()  # what inode reuse looks like: (device, inode) of the record now match
        document["launches"]["builder"].update(device=info.st_dev, inode=info.st_ino)
        self.write(document)
        self.refused("recorded fresh launch")
        self.assertEqual((self.build / "authorized_keys").read_text(encoding="utf-8"), "ssh-ed25519 AAAA operator\n")

    def test_a_real_delete_and_recreate_is_refused_whether_or_not_the_inode_is_reused(self):
        self.need_identity()
        self.launch()
        recorded = self.document()["launches"]["builder"]["inode"]
        for attempt in range(200):
            self.recreate()
            if self.build.stat().st_ino == recorded:
                break
        self.refused("recorded fresh launch")

    def test_a_record_without_the_recreation_identity_is_refused(self):
        self.need_identity()
        self.launch()
        (self.build / "work.txt").write_text("own work", encoding="utf-8")
        document = self.document()
        del document["identities"]  # a record written before this binding existed
        self.write(document)
        self.refused("recorded fresh launch")

    def test_a_filesystem_that_reports_neither_identity_refuses_every_relaunch(self):
        with no_generation(), no_birth_time():
            self.launch()  # a fresh launch still runs and records what it can
            self.assertEqual(self.document()["identities"]["builder"], {"generation": None, "birth_ns": None})
            (self.build / "work.txt").write_text("own work", encoding="utf-8")
            self.refused("neither an inode generation nor a birth time")

    def test_either_identity_alone_binds_a_relaunch(self):
        for name, missing in (("generation only", no_birth_time), ("birth time only", no_generation)):
            with self.subTest(name):
                self.state.unlink(missing_ok=True)
                shutil.rmtree(self.build)
                self.private("build")
                with missing():
                    self.launch()
                    identity = self.document()["identities"]["builder"]
                    if identity["generation"] is None and identity["birth_ns"] is None:
                        self.skipTest(f"{name}: not reported by this filesystem")
                    (self.build / "work.txt").write_text("own work", encoding="utf-8")
                    self.launch(relaunch=True)
                    self.recreate()
                    info = self.build.stat()
                    document = self.document()
                    document["launches"]["builder"].update(device=info.st_dev, inode=info.st_ino)
                    self.write(document)
                    self.refused("recorded fresh launch")

    def test_the_identity_is_read_from_the_recorded_object_only(self):
        info = self.build.stat()
        other = self.private("other")
        with self.assertRaisesRegex(WorkspacePolicyError, "changed identity"):
            workspace_policy._recreation_identity(other, (info.st_dev, info.st_ino))
        link = self.base / "link"
        link.symlink_to(self.build, target_is_directory=True)
        with self.assertRaisesRegex(WorkspacePolicyError, "could not be verified"):
            workspace_policy._recreation_identity(link, (info.st_dev, info.st_ino))

    def test_a_malformed_identities_map_is_not_a_launch_record(self):
        self.launch()
        document = self.document()
        document["identities"] = ["builder"]
        self.write(document)
        self.refused("not a workspace launch record")


if __name__ == "__main__":
    unittest.main()
