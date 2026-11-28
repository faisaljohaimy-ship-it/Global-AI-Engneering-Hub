"""Regressions for the build-fixes-3 re-check of the generated application (templates/app-stdlib): F4.

The generated scoping test proves write scoping with a role without '*' that may both read and
write. When no such role exists it used to return early and pass vacuously; it now reports the
write side as skipped, with a reason. Builds the reference application with the Master Build
Engine (helpers from tests/test_build_fixes_recheck_app.py) and runs its own generated test on a
copy whose schema gives no scoped role a write permission. No network beyond loopback.
"""
import importlib.util
import json
import pathlib
import shutil
import unittest

_SPEC = importlib.util.spec_from_file_location("_build_fixes_recheck_app",
                                               pathlib.Path(__file__).with_name("test_build_fixes_recheck_app.py"))
_RECHECK = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_RECHECK)
SCOPED = _RECHECK.SCOPED


class WriteScopingIsNeverVacuousTests(_RECHECK.MutatedApp):
    def read_only_copy(self):
        """A copy of the application where every role without '*' keeps only its read permissions."""
        copy = self.tmp / "mutants" / "no-scoped-writer"
        if copy.exists():
            shutil.rmtree(copy)
        shutil.copytree(self.app, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        path = copy / "app/schema.json"
        schema = json.loads(path.read_text(encoding="utf-8"))
        roles = schema["auth"]["roles"]
        self.assertIn("scoping", schema["auth"])
        changed = 0
        for name, permissions in roles.items():
            if "*" not in permissions:
                kept = [p for p in permissions if p.split(":")[0] == "read"]
                changed += kept != permissions
                roles[name] = kept
        self.assertGreater(changed, 0, "the reference schema has a scoped role that writes")
        path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        return copy

    def test_the_shipped_scoping_test_exercises_the_write_side(self):
        code, output = _RECHECK.run_generated(self.app, self.tmp, [SCOPED])
        self.assertEqual(code, 0, output)
        self.assertNotIn("skipped", output)

    def test_no_scoped_writer_is_reported_as_skipped_not_passed(self):
        code, output = _RECHECK.run_generated(self.read_only_copy(), self.tmp, ["-v", SCOPED])
        self.assertEqual(code, 0, output)
        self.assertIn("skipped", output)
        self.assertIn("write scoping not exercised", output)


if __name__ == "__main__":
    unittest.main()
