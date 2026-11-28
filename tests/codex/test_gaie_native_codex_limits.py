"""Check the native Codex verifier's subprocess output and time boundaries."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from scripts import verify_gaie_native_codex as verifier


class NativeCodexCommandLimits(unittest.TestCase):
    def run_child(self, source):
        return verifier.run_json([sys.executable, "-I", "-c", source], Path.cwd(),
                                 {"PATH": os.defpath}, "Native discovery fixture")

    def test_json_at_output_limit_succeeds(self):
        with patch.object(verifier, "MAX_JSON_BYTES", 2):
            self.assertEqual(self.run_child("import sys\nsys.stdout.write('[]')"), [])

    def test_output_above_limit_is_refused(self):
        with patch.object(verifier, "MAX_JSON_BYTES", 32):
            with self.assertRaisesRegex(ValueError, "Native discovery fixture exceeded the output limit"):
                self.run_child("print(' ' * 64)")

    def test_stderr_is_excluded_from_json_and_limit(self):
        with patch.object(verifier, "MAX_JSON_BYTES", 2):
            source = "import sys\nsys.stderr.write('x' * 128)\nsys.stdout.write('[]')"
            self.assertEqual(self.run_child(source), [])

    def test_child_must_exit_within_deadline(self):
        with patch.object(verifier, "TIMEOUT", 0.2):
            with self.assertRaisesRegex(ValueError, "Native discovery fixture timed out"):
                self.run_child("import os\nimport time\nos.close(1)\ntime.sleep(5)")


if __name__ == "__main__":
    unittest.main()
