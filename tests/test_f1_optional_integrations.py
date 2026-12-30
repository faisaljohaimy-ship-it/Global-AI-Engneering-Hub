"""Run the scoped optional-integrations tests in the normal repository suite."""
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/ultra-context-optimization/scripts"


class OptionalIntegrationTests(unittest.TestCase):
    def test_offline_optional_profiles(self):
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_optional_profile"],
                             cwd=SCRIPTS, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
