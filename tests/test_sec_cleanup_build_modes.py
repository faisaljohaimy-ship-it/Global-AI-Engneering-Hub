"""sec-cleanup item 4 (SP/requests/sec-fixes-2.json, last entry): the generated application's .git and
.gaie/factory are private whatever the caller's umask.

Measured before (SP/work/sec-cleanup/item4-before.txt, a build under umask 0): .git held 93 directories 0777 and
7 files 0666, .gaie/factory 4 directories 0777 and 50 files 0666. They sit inside the 0700 application root, so no
other user could reach them, but they now match the scaffold _write_files writes: directories 0700, files 0600
(Git's read-only objects 0400). Builds run with verify=False: no generated test is executed.

SP/requests/sec-cleanup.json entry 10: .gaie/repository-request.json, written by request_repository, still followed
the umask (0666 under umask 0) and was written through a link planted at its path. It is now opened with O_NOFOLLOW
and kept 0600 like the factory evidence.
"""
import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import build_engine  # noqa: E402
from tests.test_build_engine import NOW, main_revision, scenario_a_spec  # noqa: E402


def modes(root):
    """{relative path: (kind, mode)} of `root` and everything below it, links not followed."""
    found = {}
    for path in [root, *root.rglob("*")]:
        info = path.lstat()
        kind = "dir" if stat.S_ISDIR(info.st_mode) else "file" if stat.S_ISREG(info.st_mode) else "other"
        found[str(path.relative_to(root)) or "."] = (kind, stat.S_IMODE(info.st_mode))
    return found


class BuildModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.revision = main_revision()

    def build(self, umask):
        temporary = tempfile.TemporaryDirectory(prefix="gaie-scb-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(temporary.cleanup)
        base = pathlib.Path(temporary.name)
        (base / "workspace").mkdir()
        previous = os.umask(umask)
        try:
            report = build_engine.build(scenario_a_spec(), out_dir=base / "workspace" / "project-management",
                                        hub_revision=self.revision, workspace=base / "workspace",
                                        environ={"GAIE_HOME": str(base / "gaie-home")}, now=NOW, verify=False)
        finally:
            os.umask(previous)
        return pathlib.Path(report["out_dir"]), report

    def assert_private(self, root, *, read_only_files=False):
        found = modes(root)
        self.assertTrue(found)
        allowed = {("dir", 0o700), ("file", 0o600)} | ({("file", 0o400)} if read_only_files else set())
        unexpected = {path: (kind, oct(mode)) for path, (kind, mode) in found.items() if (kind, mode) not in allowed}
        self.assertEqual(unexpected, {}, root)

    def test_git_and_factory_evidence_are_private_under_the_widest_umask(self):
        app, report = self.build(0)
        self.assert_private(app / ".git", read_only_files=True)
        self.assert_private(app / build_engine.FACTORY_DIR)
        self.assertGreaterEqual(len(modes(app / build_engine.FACTORY_DIR)), 50)
        self.assertEqual(stat.S_IMODE((app / ".gaie").stat().st_mode), 0o700)
        # Git still works on the repository it made, and the factory evidence is still readable and valid
        listed = subprocess.run(["git", "-C", str(app), "log", "--format=%H"], capture_output=True, text=True,
                                env={"PATH": os.environ.get("PATH", ""), "HOME": str(app), "GIT_CONFIG_NOSYSTEM": "1",
                                     "GIT_CONFIG_GLOBAL": os.devnull})
        self.assertEqual(listed.stdout.split()[-1], report["source_commit"])
        self.assertEqual(build_engine.evaluate(app)["verified_count"], report["factory"]["verified_count"])

    def test_the_umask_changes_neither_the_modes_nor_the_commits(self):
        wide, wide_report = self.build(0)
        usual, usual_report = self.build(0o022)
        for relative in (".git", build_engine.FACTORY_DIR):
            with self.subTest(relative):
                self.assertEqual(set(modes(wide / relative).values()), set(modes(usual / relative).values()))
        self.assertEqual(wide_report["source_commit"], usual_report["source_commit"])

    def test_the_repository_request_is_private_under_the_widest_umask(self):
        app, _ = self.build(0)
        request = app / build_engine.REQUEST_FILE
        self.assertEqual(stat.S_IMODE(request.lstat().st_mode), 0o600)
        self.assert_private(app / ".gaie")
        # written again (publish without an approval), a wider mode left on the file is put back to 0600
        os.chmod(request, 0o666)
        previous = os.umask(0)
        try:
            build_engine.request_repository(app)
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(request.lstat().st_mode), 0o600)
        self.assertEqual(json.loads(request.read_text(encoding="utf-8"))["status"], "awaiting-approval")

    def test_the_repository_request_is_never_written_through_a_link(self):
        app, _ = self.build(0o022)
        outside_dir = tempfile.TemporaryDirectory(prefix="gaie-scl-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(outside_dir.cleanup)
        outside = pathlib.Path(outside_dir.name) / "elsewhere.json"
        outside.write_bytes(b"keep")
        request = app / build_engine.REQUEST_FILE
        request.unlink()
        request.symlink_to(outside)
        with self.assertRaises(OSError):
            build_engine.request_repository(app)
        self.assertEqual(outside.read_bytes(), b"keep")
        self.assertTrue(request.is_symlink())
        dangling = pathlib.Path(outside_dir.name) / "absent.json"
        request.unlink()
        request.symlink_to(dangling)
        with self.assertRaises(OSError):
            build_engine.request_repository(app)
        self.assertFalse(dangling.exists())


if __name__ == "__main__":
    unittest.main()
