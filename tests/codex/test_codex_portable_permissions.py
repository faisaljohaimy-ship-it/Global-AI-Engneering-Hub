"""Check staging file permissions, identity and publication preconditions."""

import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import gaie_codex_portable as installer


class CodexPortablePermissionsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="gaie-portable-permissions-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = os.open(self.root, installer.DIR_FLAGS)
        self.addCleanup(os.close, self.directory)

    def test_strict_umask_still_leaves_staged_file_readable_to_owner_only(self):
        previous = os.umask(0o777)
        try:
            name, identity = installer._stage_at(self.directory, b"managed fixture")
        finally:
            os.umask(previous)
        installer._check_staged(self.directory, name, identity, b"managed fixture")
        self.assertEqual(stat.S_IMODE((self.root / name).stat().st_mode), 0o600)

    def test_manifest_and_journal_are_private_under_permissive_umask(self):
        previous = os.umask(0)
        try:
            for name in (installer.MANIFEST, installer.JOURNAL):
                installer._write_at(self.directory, name, b"bookkeeping fixture", None)
                self.assertEqual(stat.S_IMODE((self.root / name).stat().st_mode), 0o600)
        finally:
            os.umask(previous)

    def test_cleanup_refuses_a_file_with_a_different_identity(self):
        name, _ = installer._stage_at(self.directory, b"keep this file")
        other, identity = installer._stage_at(self.directory, b"other staging file")
        with self.assertRaisesRegex(ValueError, "refusing to remove a replaced staging file"):
            installer._remove_staged(self.directory, name, identity)
        self.assertEqual((self.root / name).read_bytes(), b"keep this file")
        installer._remove_staged(self.directory, other, identity)
        self.assertFalse((self.root / other).exists())

    def test_refused_staging_validation_stops_publication(self):
        original = b"existing managed fixture"
        path = self.root / "member.txt"
        path.touch(mode=0o600)
        path.write_bytes(original)
        check_staged = installer._check_staged

        def verify_staging(directory, name, identity, content):
            expected = b"different bytes" if content == b"requested update" else content
            check_staged(directory, name, identity, expected)

        with patch.object(installer, "_check_staged", verify_staging):
            with self.assertRaisesRegex(ValueError, "staged installation file changed before publication"):
                installer._apply_change(self.directory, path.name, original, b"requested update")
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue((self.root / installer.JOURNAL).is_file())

    def test_unbound_lock_refuses_installation_before_writing_files(self):
        directory = self.root / ".agents"
        directory.mkdir(mode=0o700)
        stat_after_lock = os.stat

        def changed_binding(path, *args, **kwargs):
            if path == ".agents" and kwargs.get("follow_symlinks") is False and kwargs.get("dir_fd") is not None:
                return self.root.stat()
            return stat_after_lock(path, *args, **kwargs)

        with patch.object(installer.os, "stat", changed_binding):
            with self.assertRaisesRegex(ValueError, "installation directory moved"):
                installer.apply(directory, "install", True)
        self.assertEqual(list(directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
