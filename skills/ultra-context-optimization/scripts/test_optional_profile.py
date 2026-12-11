import unittest
from optional_profile import quality_skill


class Tests(unittest.TestCase):
    def test_quality_selector_has_no_remote_adapter(self):
        import optional_profile
        from pathlib import Path

        root = Path(__file__).resolve().parents[3]
        self.assertFalse((root / 'integrations/f1-optional/supabase-receipts.sql').exists())
        for name in ('mirror', 'lookup', 'configuration', 'receipt'):
            self.assertFalse(hasattr(optional_profile, name), name)

    def test_host_cli_returns_at_most_one_skill_and_never_claims_execution(self):
        import json
        import subprocess
        import sys
        from pathlib import Path

        script = str(Path(__file__).with_name('optional_profile.py'))
        for host, intent, extras, expected in (
            ('claude-code', 'debug', ['--verified-skill', 'systematic-debugging'], 'systematic-debugging'),
            ('codex', 'review', ['--verified-skill', 'requesting-code-review'], 'requesting-code-review'),
            ('codex', 'review', ['--verified-skill', 'requesting-code-review', '--already-covered'], None),
            ('claude-code', 'greeting', ['--verified-skill', 'systematic-debugging'], None),
        ):
            completed = subprocess.run(
                [sys.executable, '-B', script, host, intent, *extras],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(json.loads(completed.stdout), {
                'skill': expected, 'executed': False,
            })

    def test_quality_select_one(self):
        for host in ('codex', 'claude-code'):
            self.assertEqual(quality_skill(host, 'debug', ['systematic-debugging', 'test-driven-development']), 'systematic-debugging')

    def test_no_duplicate_or_missing_skill(self):
        self.assertIsNone(quality_skill('codex', 'debug'))
        self.assertIsNone(quality_skill('codex', 'debug', ['systematic-debugging'], already_covered=True))
        self.assertIsNone(quality_skill('codex', 'greeting', ['systematic-debugging']))


if __name__ == '__main__':
    unittest.main()
