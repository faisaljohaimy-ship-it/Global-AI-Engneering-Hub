"""Re-check 3 of coordinated removals (recheck-upgrade-3, item 2 residual).

The second fix let a removal run on over coordinated conjuncts, but 13 of the reviewer's 36 new phrasings still
ended "upgraded" with requested-changes-met true: the removal ended at its sentence (". And the fields.", a
semicolon, a new line), a link word ("from the app") made every later comma item a location, the signal word
"new" ended the removal, and a conjunct of function words alone ("and all", «والكل») removed nothing. Now an
open removal goes on into a following sentence that starts as its continuation, every comma item starts outside a
location, "new" is an adjective inside a removal, and a conjunct that names nothing decidable leaves the request
unsettled: such a run stops before anything is copied, it is never reported met.
"""

import json
import pathlib
import tempfile
import unittest

from engineering_os import upgrade_engine as engine
from engineering_os.upgrade_engine import UpgradeError, upgrade

try:  # SEC-07: explicit process-only opt-in where the full sandbox tier is missing (tests/_target_code_mode.py)
    from tests._target_code_mode import opt_in_without_full_tier as setUpModule
except ImportError:
    try:  # imported from the tests directory (discover -s tests)
        from _target_code_mode import opt_in_without_full_tier as setUpModule
    except ImportError:  # a tree before SEC-07
        pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "upgrade" / "taskapp"
SPEC = json.loads((FIXTURE / "gaie-spec.json").read_text(encoding="utf-8"))
NOW = 1_800_000_000
T, TA = "Upgrade the task management system and remove dead code", "طور نظام إدارة المهام واحذف الكود الميت"
# The reviewer's 36 lines (work/recheck-upgrade-3/i2/new20.txt): 34 one-line phrasings and the new-line case, which
# the line-based battery split into two lines ("... remove dead code", the control, and "and the fields"); here it is
# the one command it stands for, so 35 commands.
PHRASINGS = (
    f"{T}. And the fields.", f"{T}. Also the fields.", f"{T}. Then the columns.",
    "Upgrade the task management system. Remove dead code. And fields too.",
    f"{TA}. والحقول.", f"{TA}. وكذلك الحقول.", f"{TA}. ثم الأعمدة.",
    f"{T} from the app, fields, columns", f"{T} in the system, its fields", f"{T} from the system, the fields, the columns",
    f"{TA} من النظام، الحقول، الأعمدة", f"{TA} في التطبيق، الحقول",
    f"{T} and new fields", f"{T} and the new columns", f"{T} but also the fields", f"{T}, but the fields too",
    f"{TA} لكن الحقول أيضا", f"{TA} بل والحقول",
    f"{T}; also fields", f"{T}\nand the fields",
    f"{T} and all", f"{TA} والكل", f"{TA} وجميعها",
    "Upgrade the task management system and delete dead code and fields",
    "Upgrade the task management system and drop dead code, fields",
    "طور نظام إدارة المهام وأزل الكود الميت والحقول", "طور نظام إدارة المهام واشطب الكود الميت والخانات",
    "طور نظام إدارة المهام وألغِ الكود الميت والجداول", "طور نظام إدارة المهام واحذفوا الكود الميت والحقول",
    "طور نظام إدارة المهام وإحذف الكود الميت والحقول", f"{TA} والحقلين", f"{TA} وحقوله", f"{TA} والصلاحيات",
    f"{T} and properties", f"{T} and the whole thing",
)
# The 13 that ended "upgraded" with requested-changes-met true on 18cc8e3 (the reviewer's list, by number).
REVIEWER_MET = (PHRASINGS[0], PHRASINGS[1], PHRASINGS[2], PHRASINGS[4], PHRASINGS[7], PHRASINGS[8], PHRASINGS[9],
                PHRASINGS[11], PHRASINGS[12], PHRASINGS[13], PHRASINGS[18], PHRASINGS[20], PHRASINGS[21])
# Further continuations of the same kinds, and what must stay accepted: an engine request stays one wherever it is.
MORE_STOPPING = (f"{TA}. وأيضا الحقول", f"{TA}؛ والحقول", f"{T}\nAnd the columns", f"{T} and everything",
                 f"{T} and them", f"{T} from the app, the system", f"{T} from the app, and all fields")
ACCEPTED = {
    T: ["dead-code"], TA: ["dead-code"],
    "Upgrade the task management system and remove unused assets": ["unused-assets"],
    "Upgrade the task management system and remove slow queries": ["slow-queries"],
    f"{T} and unused assets": ["dead-code", "unused-assets"], f"{T} then unused assets": ["dead-code", "unused-assets"],
    f"{T} from the system": ["dead-code"], f"{TA} من النظام": ["dead-code"], f"{TA} والأصول المهملة": ["dead-code", "unused-assets"],
    f"{T}. And unused assets.": ["dead-code", "unused-assets"], f"{T}; then slow queries": ["dead-code", "slow-queries"],
    f"{T}\nand unused assets": ["dead-code", "unused-assets"], f"{T}, please": ["dead-code"], f"{TA} كله": ["dead-code"],
    "Upgrade the task management system and remove all unused assets": ["unused-assets"],
    "طور نظام إدارة المهام واحذف الأصول المهملة": ["unused-assets"],
    "طور نظام إدارة المهام واحذف الاستعلامات البطيئة": ["slow-queries"],
    "Upgrade the task management system": [], "طور نظام إدارة المهام": [],
}


class Removals(unittest.TestCase):
    def test_the_reviewers_phrasings_all_stop(self):
        self.assertEqual(len(PHRASINGS), 35)
        for command in PHRASINGS + MORE_STOPPING:
            with self.subTest(command=command):
                requested = engine.requested_changes(command, SPEC, ["taskapp"])
                self.assertEqual(requested["status"], "unsettled", requested.get("unmet"))
                self.assertTrue(requested["unmet"], "what was asked is named")

    def test_the_continuation_is_named_as_part_of_the_removal(self):
        for command, unmet in ((f"{T}. And the fields.", "remove or exclude: and the fields"),
                               (f"{T}\nand the fields", "remove or exclude: and the fields"),
                               (f"{TA}. والحقول.", "remove or exclude: والحقول"),
                               (f"{T} from the app, fields, columns", "remove or exclude: remove dead code from the app fields columns"),
                               (f"{T} and new fields", "remove or exclude: remove dead code and new fields"),
                               (f"{T} and all", "remove or exclude: remove dead code and all")):
            with self.subTest(command=command):
                self.assertIn(unmet, engine.requested_changes(command, SPEC, ["taskapp"])["unmet"])

    def test_engine_requests_and_controls_are_still_accepted(self):
        for command, requests in ACCEPTED.items():
            with self.subTest(command=command):
                requested = engine.requested_changes(command, SPEC, ["taskapp"])
                self.assertEqual((requested["status"], requested["unmet"]), ("ok", []))
                self.assertEqual([row["id"] for row in requested["requests"]], requests)

    def test_without_a_specification_a_continued_removal_still_stops(self):
        for command in ("Upgrade the calculator and remove dead code. And the fields.", "Upgrade the calculator and remove dead code and all"):
            self.assertEqual(engine.requested_changes(command, None)["status"], "unsettled", command)
        self.assertEqual(engine.requested_changes("Upgrade the calculator and remove dead code. And unused assets.", None)["status"],
                         "no-specification")


class UpgradeStops(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gaie-f4r-", dir="/tmp")
        self.base = pathlib.Path(self.tmp.name)
        (self.base / "home").mkdir(mode=0o700)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_reviewers_full_upgrades_stop_before_anything_is_copied(self):
        for number, command in enumerate(REVIEWER_MET + (PHRASINGS[19],)):  # the 13, and the new-line case
            with self.subTest(command=command):
                with self.assertRaises(UpgradeError) as caught:
                    upgrade(FIXTURE, command=command, workdir=self.base / f"wd-{number}", now=NOW,
                            environ={"GAIE_HOME": str(self.base / "home")})
                self.assertIn("Requested change not settled (unsettled: remove or exclude: ", str(caught.exception))
                self.assertFalse((self.base / f"wd-{number}").exists())


if __name__ == "__main__":
    unittest.main()
