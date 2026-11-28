"""Defensive regression tests for scoped install and storage interruption."""

import errno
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
        for parent in reversed(foreign.relative_to(self.root).parents):
            (self.root / parent).mkdir(mode=0o700, exist_ok=True)
        foreign.write_bytes(content[foreign_path])
        foreign.chmod(0o600)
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

    def test_concurrent_edit_at_removal_leaves_the_edit_and_recovers_ownership(self):
        directory = self.root / ".agents"
        installer.apply(directory, "install", True)
        relative = "skills/gaie-audit/REFERENCE.md"
        target = directory / relative
        original_rename = os.rename
        edited = b"concurrent local edit\n"

        def edit_before_rename(source, destination, **kwargs):
            if source == target.name and target.is_file():
                self.assertTrue(os.path.samestat(target.parent.stat(), os.fstat(kwargs["src_dir_fd"])))
                target.write_bytes(edited)
            return original_rename(source, destination, **kwargs)

        with patch.object(installer.os, "rename", edit_before_rename):
            with self.assertRaisesRegex(ValueError, "modified during installation"):
                installer.apply(directory, "uninstall", True)

        result = installer.apply(directory, "uninstall", True)
        self.assertEqual(result[relative], "preserved: locally modified")
        self.assertEqual(target.read_bytes(), edited)
        self.assertFalse((directory / installer.JOURNAL).exists())

    def test_interrupted_update_restores_previous_bytes_before_retry(self):
        directory = self.root / ".agents"
        installer.apply(directory, "install", True)
        relative = "skills/gaie-audit/REFERENCE.md"
        target = directory / relative
        old = target.read_bytes()
        desired = installer.plan()
        desired[relative] = b"updated shared reference\n"

        with patch.object(installer, "plan", return_value=desired):
            with patch.object(installer.os, "link", side_effect=OSError(errno.ENOSPC, "interrupted publication")):
                with self.assertRaises(OSError):
                    installer.apply(directory, "install", True)
            self.assertFalse(target.exists())
            saved = list(target.parent.glob(".gaie-*.tmp"))
            self.assertTrue(any(path.read_bytes() == old for path in saved))
            self.assertEqual(installer.apply(directory, "install", True)[relative], "updated")

        self.assertEqual(target.read_bytes(), desired[relative])
        self.assertFalse(list(target.parent.glob(".gaie-*.tmp")))


if __name__ == "__main__":
    unittest.main()
