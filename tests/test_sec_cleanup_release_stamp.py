"""sec-cleanup item 6 (SP/requests/recheck-fixes-2.json (d)): release timestamps are ASCII digits only.

Before: STAMP used \\d, which in Python's Unicode mode also matches Arabic-Indic, extended Arabic-Indic and
full-width digits; release_engine._now('٢٠٢٦-01-02T12:00:00Z') returned the string and an owner authorization
with such an `at` was accepted and recorded verbatim. Now both are refused with the stated shape.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import release_engine as engine  # noqa: E402

COMMIT = "0" * 40
LOOK_ALIKES = {
    "arabic-indic year": "٢٠٢٦-01-02T12:00:00Z",
    "extended arabic-indic day": "2026-01-۰۲T12:00:00Z",
    "full-width hour": "2026-01-02T１２:00:00Z",
    "devanagari second": "2026-01-02T12:00:०९Z",
}


def authorization(at):
    return {"schema": engine.AUTHORIZATION_SCHEMA, "commit": COMMIT, "version": "1.0.0",
            "tag": "engineering-os-v1.0.0", "authorized_by": "owner", "reference": "SYNTHETIC test authorization",
            "at": at}


class StampTests(unittest.TestCase):
    def test_an_ascii_timestamp_is_still_accepted(self):
        self.assertEqual(engine._now("2026-01-02T12:00:00Z"), "2026-01-02T12:00:00Z")
        refusals, _ = engine.check_authorization(authorization("2026-11-28T00:00:00Z"), COMMIT, "1.0.0",
                                                 "engineering-os-v1.0.0")
        self.assertEqual(refusals, [])

    def test_non_ascii_digits_are_refused_as_now(self):
        for name, stamp in LOOK_ALIKES.items():
            with self.subTest(name), self.assertRaisesRegex(engine.ReleaseError, "now: YYYY-MM-DDTHH:MM:SSZ"):
                engine._now(stamp)

    def test_non_ascii_digits_are_refused_in_the_owner_authorization(self):
        for name, stamp in LOOK_ALIKES.items():
            with self.subTest(name):
                refusals, record = engine.check_authorization(authorization(stamp), COMMIT, "1.0.0",
                                                              "engineering-os-v1.0.0")
                self.assertIsNone(record)
                self.assertEqual([row["code"] for row in refusals], ["authorization-invalid"])

    def test_the_pattern_names_ascii_digits_only(self):
        self.assertNotIn("\\d", engine.STAMP.pattern)
        self.assertIsNone(engine.STAMP.fullmatch("2026-01-02T12:00:00Z\n"))


if __name__ == "__main__":
    unittest.main()
