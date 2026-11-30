import json
from pathlib import Path
import stat
import tempfile
import unittest

from scripts import install_gaie_plugin as installer


class PluginInstallTest(unittest.TestCase):
    def setUp(self):
        self.working = tempfile.TemporaryDirectory()
        self.addCleanup(self.working.cleanup)
        self.root = Path(self.working.name).resolve()
        self.instructions = self.root / "AGENTS.md"
        self.version = installer.release_version()

    def execute(self, command, *, target=None, scope="global", applied=True, version=None):
        return installer.operate(command, scope, target or self.root, version or self.version, applied)

    def test_marketplace_package_matches_release_pin(self):
        plugin = installer.MANIFEST.parent.parent
        repository = plugin.parents[1]
        marketplace = json.loads((repository / ".agents/plugins/marketplace.json").read_text())
        config = next(entry for entry in marketplace["plugins"] if entry["name"] == "gaie-universal")
        self.assertEqual((repository / config["source"]["path"]).resolve(), plugin)
        skill = plugin / "skills/gaie-universal/SKILL.md"
        self.assertTrue(skill.read_text().startswith("---\nname: gaie-universal\n"))

    def test_existing_repo_instructions_survive_repeat_and_rollback(self):
        (self.root / ".git").mkdir()
        original = "# Existing\r\nتوجيه".encode()
        self.instructions.write_bytes(original)
        self.instructions.chmod(0o640)
        self.assertEqual(self.execute("install", scope="repo", applied=False), ("would install", None))
        self.assertEqual(self.instructions.read_bytes(), original)
        self.assertEqual(self.execute("install", scope="repo"), ("installed", self.version))
        self.assertEqual(self.execute("install", scope="repo"), ("unchanged", self.version))
        installed = self.instructions.read_bytes()
        self.assertEqual(installed.count(b"gaie-universal:begin"), 1)
        self.assertEqual(stat.S_IMODE(self.instructions.stat().st_mode), 0o640)
        later = b"\n# Another owner instruction\n"
        self.instructions.write_bytes(installed + later)
        self.assertEqual(self.execute("rollback", scope="repo"), ("rolled back", None))
        self.assertEqual(self.instructions.read_bytes(), original + later)
        self.assertEqual(stat.S_IMODE(self.instructions.stat().st_mode), 0o640)

    def test_global_preserves_absent_or_empty_file_state(self):
        new_home = self.root / "new-codex-home"
        new_file = new_home / "AGENTS.md"
        self.assertEqual(self.execute("install", target=new_home, applied=False), ("would install", None))
        self.assertFalse(new_home.exists())
        self.assertEqual(self.execute("install", target=new_home), ("installed", self.version))
        self.assertTrue(new_file.is_file())
        self.assertEqual(self.execute("rollback", target=new_home), ("rolled back", None))
        self.assertFalse(new_file.exists())
        self.instructions.touch()
        self.execute("install")
        self.execute("rollback")
        self.assertEqual(self.instructions.read_bytes(), b"")

    def test_preserves_edited_block_and_different_version(self):
        self.execute("install")
        installed = self.instructions.read_bytes()
        with self.assertRaisesRegex(ValueError, "installed version"):
            self.execute("rollback", version="99.0.0")
        self.assertEqual(self.instructions.read_bytes(), installed)
        edited = installed.replace(b"approval", b"updated approval", 1)
        self.instructions.write_bytes(edited)
        with self.assertRaisesRegex(ValueError, "edited GAIE"):
            self.execute("rollback")
        self.assertEqual(self.instructions.read_bytes(), edited)

    def test_rejects_linked_file_and_protected_hub(self):
        external = self.root / "external"
        external.write_bytes(b"protect this")
        self.instructions.symlink_to(external)
        with self.assertRaisesRegex(ValueError, "unsafe file"):
            self.execute("install")
        self.assertEqual(external.read_bytes(), b"protect this")
        self.instructions.unlink()
        for marker in installer.HUB_MARKERS:
            path = self.root / marker
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture")
        with self.assertRaisesRegex(ValueError, "protected"):
            self.execute("install")
        self.assertFalse(self.instructions.exists())


if __name__ == "__main__":
    unittest.main()
