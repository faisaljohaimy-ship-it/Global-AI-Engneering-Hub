"""sec-cleanup item 2 (SP/requests/isolation-fixes-2.json item 3, recheck-isolation item 5): private-state owner
checks compare st_uid with the effective uid, as governor.py does since F7.

A process creates files with its effective uid. With the real uid compared instead, a caller whose real and
effective uids differ (after os.seteuid, or a set-uid wrapper) was refused its own private state; the checks only
ever failed closed. Each case below makes the real uid differ (os.getuid mocked to euid + 1) and expects the
caller's own state to be accepted, then makes the state look foreign (os.geteuid mocked to euid + 1) and expects
the same check to refuse it. Everything lives in private temporary directories; no network, no model.
"""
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

from engineering_os import control_plane, gaie_memory, memory, orchestration, project_registry  # noqa: E402

EUID = os.geteuid()


def real_uid_differs():
    return mock.patch.object(os, "getuid", return_value=EUID + 1)


def state_is_foreign():
    return mock.patch.object(os, "geteuid", return_value=EUID + 1)


class Private(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="gaie-scu-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, folder, True)
        self.base = pathlib.Path(os.path.realpath(folder))
        os.chmod(self.base, 0o700)

    def private(self, *parts):
        path = self.base
        for part in parts:  # every level private, whatever the umask
            path = path / part
            path.mkdir(mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        return path

    def private_file(self, path):
        path.write_text("", encoding="utf-8")
        os.chmod(path, 0o600)
        return path


class ControlPlaneStateDirTests(Private):
    def test_the_state_directory_owner_is_the_effective_uid(self):
        state = self.private("state")
        with real_uid_differs():
            self.assertEqual(control_plane._context({"state_dir": str(state)})["state_dir"], state)
        with state_is_foreign(), self.assertRaisesRegex(control_plane.ControlPlaneError, "user-owned private directory"):
            control_plane._context({"state_dir": str(state)})


class MemoryStoreOwnerTests(Private):
    def test_a_read_only_store_directory_owner_is_the_effective_uid(self):
        state = self.private("memory", "demo")
        with real_uid_differs():
            self.assertEqual(memory.MemoryStore(state, project="demo", read_only=True).directory, state)
        with state_is_foreign(), self.assertRaisesRegex(memory.CoordinationError, "user-owned mode 0700"):
            memory.MemoryStore(state, project="demo", read_only=True)

    def test_a_read_only_project_root_owner_is_the_effective_uid(self):
        root = self.private("memory")
        self.private("memory", "demo")
        with real_uid_differs():
            self.assertEqual(memory.MemoryStore.for_project(root, "demo", read_only=True).directory, root / "demo")
        with state_is_foreign(), self.assertRaisesRegex(memory.CoordinationError, "user-owned mode 0700"):
            memory.MemoryStore.for_project(root, "demo", read_only=True)


class GaieMemoryOwnerTests(Private):
    def setUp(self):
        super().setUp()
        self.home = self.private("home")
        self.private("home", "memory", "demo")
        self.memory = gaie_memory.Memory("demo", {"GAIE_HOME": str(self.home)})

    def test_the_reader_checks_the_memory_root_against_the_effective_uid(self):
        with real_uid_differs():
            self.assertIsNone(self.memory.reader())  # nothing recorded yet: accepted, nothing created
        with state_is_foreign(), self.assertRaisesRegex(gaie_memory.MemoryError_, "caller-owned mode 0700"):
            self.memory.reader()

    def test_the_journal_directories_are_checked_against_the_effective_uid(self):
        with real_uid_differs():
            gaie_memory._journal_guard(self.memory)
        with state_is_foreign(), self.assertRaisesRegex(gaie_memory.MemoryError_, "owned by another user"):
            gaie_memory._journal_guard(self.memory)

    def test_the_journal_file_is_checked_against_the_effective_uid(self):
        self.private_file(self.memory.journal)
        with real_uid_differs():
            os.close(gaie_memory._private_file(self.memory, gaie_memory.JOURNAL, os.O_RDONLY, "memory journal"))
        with state_is_foreign(), self.assertRaisesRegex(gaie_memory.MemoryError_, "memory journal is owned by another user"):
            gaie_memory._private_file(self.memory, gaie_memory.JOURNAL, os.O_RDONLY, "memory journal")


class OrchestrationOwnerTests(Private):
    def test_the_state_directory_owner_is_the_effective_uid(self):
        state = self.private("orchestration")
        with real_uid_differs():
            self.assertEqual(orchestration._safe_directory(state), state)
        with state_is_foreign(), self.assertRaisesRegex(orchestration.CoordinationError, "user-owned mode 0700"):
            orchestration._safe_directory(state)

    def test_a_state_file_owner_is_the_effective_uid(self):
        path = self.private_file(self.private("orchestration") / "store.json")
        with real_uid_differs():
            os.close(orchestration._open_private(path, os.O_RDONLY))
        with state_is_foreign(), self.assertRaisesRegex(orchestration.CoordinationError, "owner"):
            orchestration._open_private(path, os.O_RDONLY)


class ProjectRegistryOwnerTests(Private):
    def test_the_private_registry_home_owner_is_the_effective_uid(self):
        path = self.private("gaie-home") / "projects.json"
        with real_uid_differs():
            project_registry._write(path, [])
        self.assertTrue(path.is_file())
        written = path.read_bytes()
        with state_is_foreign(), self.assertRaisesRegex(project_registry.RegistryError, "belong to the current user"):
            project_registry._write(path, [{"id": "foreign"}])
        self.assertEqual(path.read_bytes(), written)  # refused before anything was written


class NoRealUidComparisonLeftTests(unittest.TestCase):
    def test_no_owner_check_of_these_modules_reads_the_real_uid(self):
        for module in (control_plane, gaie_memory, memory, orchestration, project_registry):
            with self.subTest(module=module.__name__):
                self.assertNotIn("os.getuid()", pathlib.Path(module.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
