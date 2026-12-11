"""Check the shipped F1-scoped Claude Code skills without a model or network."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = {
    "systematic-debugging": {"condition-based-waiting.md", "defense-in-depth.md", "root-cause-tracing.md"},
    "test-driven-development": {"writing-good-tests.md"},
    "requesting-code-review": {"code-reviewer.md"},
    "verification-before-completion": set(),
}
PIN = "22f0b463e7a5e579904dd6211a520321035526f7"


class ClaudeScopedSkillTests(unittest.TestCase):
    def test_release_contains_pinned_project_only_skills(self):
        for name, companions in SKILLS.items():
            with self.subTest(skill=name):
                path = ROOT / ".claude" / "skills" / name
                expected = {"SKILL.md", "LICENSE", "ORIGIN.txt"} | companions
                self.assertTrue(path.is_dir(), f"missing released skill {name}")
                self.assertEqual({p.name for p in path.iterdir()}, expected)
                for entry in path.iterdir():
                    self.assertTrue(entry.is_file() and not entry.is_symlink())
                self.assertIn(PIN, (path / "ORIGIN.txt").read_text(encoding="utf-8"))
                self.assertIn("MIT License", (path / "LICENSE").read_text(encoding="utf-8"))
                skill = (path / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn(f"name: {name}\n", skill)
                self.assertIn("Apply only when the F1 router chooses this phase.", skill)
                self.assertIn("Skip if F1 already covers the work.", skill)
                self.assertIn("Never invoke another skill from this skill.", skill)
                self.assertNotRegex(skill.lower(), r"superpowers:|dispatch a |delete code|revert the fix")
                tracked = subprocess.run(
                    ["git", "ls-files", "--", path.relative_to(ROOT).as_posix()],
                    cwd=ROOT, check=True, capture_output=True, text=True,
                )
                self.assertEqual({Path(line).name for line in tracked.stdout.splitlines()}, expected)


if __name__ == "__main__":
    unittest.main()
