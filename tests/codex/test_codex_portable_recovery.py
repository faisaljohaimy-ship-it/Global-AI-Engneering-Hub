"""Defensive regression tests for scoped install and storage interruption."""

import errno
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import gaie_codex_portable as installer


class CodexPortableRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="gaie-portable-recovery-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def single_file(self, directory, command, content=b"installed version"):
        with patch.object(installer, "plan", return_value={"example.md": content}):
            return installer.apply(directory, command, True)

    @staticmethod
    def write_private_fixture(path, content):
        path.touch(mode=0o600)
        path.write_bytes(content)

    def test_apply_rejects_a_target_root_writable_by_others(self):
        for writable_mode in (0o770, 0o707):
            with self.subTest(mode=oct(writable_mode)):
                target = self.root / f"project-{writable_mode:o}"
                target.mkdir()
                target.chmod(writable_mode)
                directory = target / ".agents"
                with self.assertRaises((ValueError, OSError)):
                    installer.apply(directory, "install", True)
                self.assertFalse(directory.exists())

    def test_creates_discovery_directory_relative_to_the_open_target(self):
        directory = self.root / ".agents"
        target_identity = self.root.stat()
        mkdir = os.mkdir
        opened = []

        def observed_mkdir(path, mode=0o777, *, dir_fd=None):
            if Path(path).name == directory.name:
                self.assertEqual(path, directory.name)
                self.assertIsNotNone(dir_fd)
                opened.append(os.fstat(dir_fd))
            return mkdir(path, mode, dir_fd=dir_fd)

        with patch.object(installer.os, "mkdir", observed_mkdir):
            installer.apply(directory, "install", True)

        self.assertEqual(len(opened), 1)
        self.assertTrue(os.path.samestat(opened[0], target_identity))
        self.assertTrue(directory.is_dir())

    def test_retry_after_storage_interruption_preserves_uninstall_ownership(self):
        directory = self.root / ".agents"
        content = installer.plan()
        foreign_path = "skills/gaie-audit/REFERENCE.md"
        foreign = directory / foreign_path
        for path in (directory, directory / "skills", foreign.parent):
            path.mkdir(mode=0o700)
        self.write_private_fixture(foreign, content[foreign_path])
        write = installer._write_at

        def interrupted_write(root_fd, relative, payload, previous):
            if relative == installer.MANIFEST:
                raise OSError(errno.ENOSPC, "injected storage interruption before manifest publication")
            return write(root_fd, relative, payload, previous)

        with patch.object(installer, "_write_at", interrupted_write):
            with self.assertRaises(OSError) as failure:
                installer.apply(directory, "install", True)
        self.assertEqual(failure.exception.errno, errno.ENOSPC)
        journal = directory / "gaie-codex-apply.json"
        self.assertTrue(journal.is_file(), "installation must leave recovery information after interruption")
        pending = journal.read_bytes()
        with self.assertRaisesRegex(ValueError, "recovery is pending"):
            installer.apply(directory, "verify")
        self.assertEqual(journal.read_bytes(), pending)

        installer.apply(directory, "install", True)
        self.assertEqual(set(installer.apply(directory, "verify").values()), {"current"})
        removed = installer.apply(directory, "uninstall", True)

        self.assertEqual(set(removed), set(content) - {foreign_path})
        self.assertTrue(all(not (directory / relative).exists() for relative in removed))
        self.assertEqual(foreign.read_bytes(), content[foreign_path])
        self.assertFalse((directory / installer.MANIFEST).exists())
        self.assertFalse(journal.exists())

    def test_save_after_initial_check_survives_owned_update_and_removal(self):
        rename = os.rename

        def editor_save(source, backup, *, src_dir_fd, dst_dir_fd):
            change = self.root / "editor-save"
            self.write_private_fixture(change, b"operator change")
            os.replace(change, source, dst_dir_fd=src_dir_fd)
            return rename(source, backup, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

        for command in ("install", "uninstall"):
            with self.subTest(command=command):
                project = self.root / command
                project.mkdir(mode=0o700)
                directory = project / ".agents"
                self.single_file(directory, "install")
                with patch.object(installer.os, "rename", editor_save):
                    with self.assertRaisesRegex(ValueError, "file was modified during installation"):
                        self.single_file(directory, command, b"updated version")
                file = directory / "example.md"
                self.assertEqual(file.read_bytes(), b"operator change")
                self.assertIn("preserved", self.single_file(directory, command, b"updated version")[file.name])
                self.assertEqual(file.read_bytes(), b"operator change")
                self.assertFalse(list(directory.glob(".gaie-*")))
                self.assertFalse((directory / installer.JOURNAL).exists())

    def test_save_after_move_cannot_be_overwritten_by_update(self):
        directory = self.root / ".agents"
        self.single_file(directory, "install")
        link = installer._link_at

        def editor_save(descriptor, source, destination):
            self.assertTrue(source.endswith(".tmp"))
            file = directory / destination
            self.assertFalse(file.exists())
            self.write_private_fixture(file, b"operator change")
            link(descriptor, source, destination)

        with patch.object(installer, "_link_at", editor_save):
            with self.assertRaises(FileExistsError):
                self.single_file(directory, "install", b"updated version")
        self.assertEqual(self.single_file(directory, "install", b"updated version"), {
            "example.md": "preserved: unowned or locally modified",
        })
        self.assertEqual((directory / "example.md").read_bytes(), b"operator change")
        self.assertFalse(list(directory.glob(".gaie-*")))

    def test_save_after_move_survives_removal_and_keeps_original_ownership(self):
        directory = self.root / ".agents"
        self.single_file(directory, "install")
        rename = os.rename

        def editor_save(source, backup, *, src_dir_fd, dst_dir_fd):
            rename(source, backup, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
            self.write_private_fixture(directory / source, b"operator change")

        with patch.object(installer.os, "rename", editor_save):
            self.assertEqual(self.single_file(directory, "uninstall"), {"example.md": "preserved: locally modified"})
        file = directory / "example.md"
        self.assertEqual(file.read_bytes(), b"operator change")
        file.write_bytes(b"installed version")
        self.assertEqual(self.single_file(directory, "uninstall"), {"example.md": "removed"})
        self.assertFalse(list(directory.iterdir()))

    def test_two_saves_keep_visible_and_displaced_operator_bytes(self):
        directory = self.root / ".agents"
        self.single_file(directory, "install")
        rename = os.rename

        def editor_saves(source, backup, *, src_dir_fd, dst_dir_fd):
            change = self.root / "editor-save"
            self.write_private_fixture(change, b"first operator change")
            os.replace(change, source, dst_dir_fd=src_dir_fd)
            rename(source, backup, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
            self.write_private_fixture(directory / source, b"second operator change")

        with patch.object(installer.os, "rename", editor_saves):
            with self.assertRaisesRegex(ValueError, r"concurrent installation edits preserved at example\.md and \.gaie-"):
                self.single_file(directory, "install", b"updated version")
        with self.assertRaisesRegex(ValueError, "concurrent installation edits preserved"):
            self.single_file(directory, "install", b"updated version")
        self.assertEqual((directory / "example.md").read_bytes(), b"second operator change")
        backups = list(directory.glob(".gaie-*.backup"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), b"first operator change")

    def test_recovery_checks_displaced_file_identity_even_when_the_bytes_match(self):
        directory = self.root / ".agents"
        self.single_file(directory, "install")
        with patch.object(installer, "_link_at", side_effect=OSError(errno.ENOSPC, "storage interruption")):
            with self.assertRaises(OSError):
                self.single_file(directory, "install", b"updated version")
        backup, = directory.glob(".gaie-*.backup")
        replacement = self.root / "replacement"
        self.write_private_fixture(replacement, backup.read_bytes())
        replacement_inode = replacement.stat()
        os.replace(replacement, backup)
        with self.assertRaisesRegex(ValueError, "concurrent installation edit restored at example.md"):
            self.single_file(directory, "install", b"updated version")
        file = directory / "example.md"
        self.assertTrue(os.path.samestat(file.stat(), replacement_inode))
        self.assertEqual(file.read_bytes(), b"installed version")
        self.assertFalse((directory / installer.JOURNAL).exists())

    def test_interrupted_update_recovers_and_remains_uninstallable(self):
        directory = self.root / ".agents"
        self.single_file(directory, "install")
        with patch.object(installer, "_link_at", side_effect=OSError(errno.ENOSPC, "storage interruption")):
            with self.assertRaises(OSError) as failure:
                self.single_file(directory, "install", b"updated version")
        self.assertEqual(failure.exception.errno, errno.ENOSPC)
        self.assertFalse((directory / "example.md").exists())
        self.assertEqual(self.single_file(directory, "install", b"updated version"), {"example.md": "updated"})
        self.assertEqual((directory / "example.md").read_bytes(), b"updated version")
        self.assertEqual(self.single_file(directory, "uninstall"), {"example.md": "removed"})
        self.assertFalse(list(directory.iterdir()))

    def test_previous_version_pending_journal_is_still_recoverable(self):
        directory = self.root / ".agents"
        with patch.object(installer, "_record_ownership", side_effect=OSError(errno.ENOSPC, "storage interruption")):
            with self.assertRaises(OSError):
                self.single_file(directory, "install")
        journal = directory / installer.JOURNAL
        pending = json.loads(journal.read_bytes())
        self.assertIsNone(pending.pop("backup"))
        self.assertIsNone(pending.pop("backup_identity"))
        pending["schema_version"] = 1
        journal.write_bytes(installer._encoded(pending))
        self.assertEqual(self.single_file(directory, "uninstall"), {"example.md": "removed"})
        self.assertFalse(list(directory.iterdir()))


if __name__ == "__main__":
    unittest.main()
