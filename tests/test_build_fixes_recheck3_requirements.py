"""Regressions for the build-fixes-3 re-check of engineering_os.requirements (L15): W2-RQ-01 residual 3.

F1: an unvocalised Arabic imperfect verb after a role or locale name («والمدير يحذف» is also "the
manager deletes") is asked about, never applied; only a participle («محذوف», «ملغى») applies it.
F2: a name that modifies what follows it ("the manager role's approval step", "the english version
of the reports") is not removed. F3: looser removal wordings in Arabic and English are asked about.
Also pins the fail-closed unknown-word bound and the absent-role guard of take_role.
Commands are parsed for real against the upgrade fixture or the real reference specification.
"""
import copy
import json
import pathlib
import unittest

from engineering_os import requirements as rq

ROOT = pathlib.Path(__file__).resolve().parents[1]
PM_COMMAND = "ابنِ نظامًا جديدًا لإدارة المشاريع"
TASK_UP, TASK_UP_AR = "upgrade the task management system ", "طور نظام إدارة المهام "
PM_UP, PM_UP_AR = "upgrade the project management system ", "طور نظام إدارة المشاريع "


def fixture():
    return json.loads((ROOT / "tests/fixtures/upgrade/taskapp/gaie-spec.json").read_text(encoding="utf-8"))


def questions(spec):
    return [question["id"] for question in spec["open_questions"]]


def role_ids(spec):
    return [role["id"] for role in spec["roles"]]


def entity_names(spec):
    return [entity["name"] for entity in spec["entities"]]


class Recheck3Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bases = {"task": fixture(), "pm": rq.parse(PM_COMMAND)}

    def assertAsked(self, rows):
        for base, command, kind, name in rows:
            with self.subTest(command):
                before = self.bases[base]
                spec = rq.parse(command, base=before)
                names = (lambda s: s["locales"]) if kind == "locale" else role_ids
                question = f"{kind}_removal:{name}"
                self.assertEqual((names(spec), entity_names(spec), questions(spec)),
                                 (names(before), entity_names(before), [question]))
                self.assertNotIn(name, names(rq.refine(spec, {question: "remove"})))
                self.assertEqual(names(rq.refine(spec, {question: "keep"})), names(before))

    def assertUnchanged(self, rows):
        for base, command in rows:
            with self.subTest(command):
                before = self.bases[base]
                spec = rq.parse(command, base=before)
                self.assertEqual((spec["locales"], role_ids(spec), entity_names(spec), questions(spec)),
                                 (before["locales"], role_ids(before), entity_names(before), []))


class ImperfectVerbTests(Recheck3Base):
    """F1: «يحذف/تحذف/يلغى/يزال/تزال» after a name are asked about; participles still apply."""

    def test_imperfect_verbs_after_a_name_are_asked(self):
        self.assertAsked((
            ("pm", PM_UP_AR + "والمدير يحذف", "role", "manager"),
            ("pm", PM_UP_AR + "والمدير يحذف كذلك", "role", "manager"),
            ("pm", PM_UP_AR + "ودور المدير يحذف أيضا", "role", "manager"),
            ("pm", PM_UP_AR + "ودور المدير يجب أن يحذف", "role", "manager"),
            ("pm", PM_UP_AR + "والمدير يلغي", "role", "manager"),
            ("pm", PM_UP_AR + "والمدير يلغى", "role", "manager"),
            ("pm", PM_UP_AR + "والمدير يزال", "role", "manager"),
            ("task", TASK_UP_AR + "والإنجليزية تحذف", "locale", "en"),
            ("task", TASK_UP_AR + "والإنجليزية تزال", "locale", "en")))

    def test_participles_after_a_name_still_apply(self):
        for base, command, kind, name in (("pm", PM_UP_AR + "ودور المدير محذوف", "role", "manager"),
                                          ("pm", PM_UP_AR + "والمدير ملغي", "role", "manager"),
                                          ("task", TASK_UP_AR + "والإنجليزية محذوفة", "locale", "en"),
                                          ("task", TASK_UP_AR + "والإنجليزية ملغاة", "locale", "en"),
                                          ("task", TASK_UP_AR + "والإنجليزية مزالة", "locale", "en")):
            with self.subTest(command):
                before = self.bases[base]
                spec = rq.parse(command, base=before)
                names = (lambda s: s["locales"]) if kind == "locale" else role_ids
                self.assertEqual((names(spec), questions(spec)), ([n for n in names(before) if n != name], []))

    def test_a_verb_with_its_own_object_or_a_negation_changes_nothing(self):
        self.assertUnchanged((("pm", PM_UP_AR + "والمدير يحذف الأعضاء"),
                              ("task", TASK_UP_AR + "والإنجليزية لا تزال مدعومة")))


class ModifierNameTests(Recheck3Base):
    """F2: a name followed by a non-filler word, or carrying a possessive 's, is not removed."""

    def test_a_name_that_modifies_what_follows_is_not_removed(self):
        self.assertUnchanged((
            ("pm", PM_UP + "and remove the manager role's approval step"),
            ("pm", PM_UP + "and disable the manager role's notifications"),
            ("pm", PM_UP + "disable the manager role's notifications"),
            ("pm", PM_UP + "and turn off the member role's export"),
            ("pm", PM_UP + "and remove the manager's approval step"),
            ("task", TASK_UP + "and turn off the english locale's date format"),
            ("task", TASK_UP + "and remove the english version of the reports")))

    def test_a_name_at_the_clause_end_or_before_a_coordinator_is_still_removed(self):
        for base, command, left in (
                ("task", TASK_UP + "and remove the english version", ["ar"]),
                ("task", TASK_UP + "and remove the arabic language and keep english", ["en"]),
                ("task", TASK_UP + "and remove english then add the export feature", ["ar"])):
            with self.subTest(command):
                spec = rq.parse(command, base=self.bases[base])
                self.assertEqual((spec["locales"], questions(spec)), (left, []))
        spec = rq.parse(PM_UP + "and remove the manager role", base=self.bases["pm"])
        self.assertEqual((role_ids(spec), questions(spec)), (["admin", "member"], []))


class LooseWordingTests(Recheck3Base):
    """F3: looser removal wordings reach the removal question (never a silent removal or nothing)."""

    def test_arabic_wordings_are_asked(self):
        self.assertAsked((
            ("task", TASK_UP_AR + "ولم نعد نحتاج الإنجليزية", "locale", "en"),
            ("pm", PM_UP_AR + "ولم نعد نحتاج دور المدير", "role", "manager"),
            ("task", TASK_UP_AR + "والإنجليزية ما نحتاجها", "locale", "en"),
            ("pm", PM_UP_AR + "ودور المدير ما نحتاجه", "role", "manager"),
            ("task", TASK_UP_AR + "ونبغى نشيل الإنجليزي", "locale", "en"),
            ("task", TASK_UP_AR + "والاستغناء عن الإنجليزية", "locale", "en"),
            ("task", TASK_UP_AR + "ومن الضروري حذف الإنجليزية", "locale", "en"),
            ("task", TASK_UP_AR + "وفيما بعد احذف الإنجليزية", "locale", "en")))

    def test_english_wordings_are_asked(self):
        self.assertAsked((
            ("task", TASK_UP + "and kill english", "locale", "en"),
            ("task", TASK_UP + "and ditch english", "locale", "en"),
            ("pm", PM_UP + "and kill the manager role", "role", "manager"),
            ("task", TASK_UP + "; english must go", "locale", "en"),
            ("task", TASK_UP + "; english is unnecessary", "locale", "en"),
            ("task", TASK_UP + "; nobody needs english", "locale", "en"),
            ("task", TASK_UP + "and remove english as well", "locale", "en"),
            ("task", TASK_UP + "; can you remove english", "locale", "en"),
            ("task", TASK_UP + "; it's time to remove english", "locale", "en"),
            ("task", TASK_UP + "and remove english from the interface", "locale", "en"),
            ("task", TASK_UP + "; english should be removed later", "locale", "en")))

    def test_loose_wordings_about_something_else_change_nothing(self):
        self.assertUnchanged((
            ("task", TASK_UP + "; english must not go"),
            ("task", TASK_UP + "and kill the english typos"),
            ("task", TASK_UP + "and remove english from the reports export header"),
            ("pm", PM_UP + "; managers must go through approval")))


class SurvivingMutantTests(Recheck3Base):
    """The fail-closed scan gives up after _FAIL_CLOSED_UNKNOWN unknown words; take_role keeps an absent
    lexicon role's name from naming no entity (so it never asks role_or_entity)."""

    def test_the_unknown_word_bound_of_the_fail_closed_scan(self):
        self.assertEqual(rq._FAIL_CLOSED_UNKNOWN, 2)
        self.assertAsked((("task", TASK_UP + "and remove the very old english", "locale", "en"),))
        self.assertUnchanged((("task", TASK_UP + "and remove the very old legacy english"),))

    def test_an_absent_role_whose_name_is_an_entity_is_not_asked_about(self):
        base = fixture()
        auditor = copy.deepcopy(base["entities"][0])
        auditor.update(name="Auditor", plural="auditors", label={"ar": "مدقق", "en": "Auditor"})
        base["entities"].append(auditor)
        self.assertNotIn("auditor", role_ids(base))
        for command in (TASK_UP + "without auditors", TASK_UP_AR + "ولا نحتاج المدقق"):
            with self.subTest(command):
                spec = rq.parse(command, base=base)
                self.assertNotIn("role_or_entity:auditor", questions(spec))
                self.assertEqual((role_ids(spec), entity_names(spec)), (["user"], ["Task", "Auditor"]))
        spec = rq.parse(TASK_UP + "and remove the auditors", base=base)
        self.assertEqual((role_ids(spec), entity_names(spec), questions(spec)), (["user"], ["Task"], []))


if __name__ == "__main__":
    unittest.main()
