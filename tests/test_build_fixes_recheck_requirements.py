"""Regressions for the recheck-build review of engineering_os.requirements (L15): the W2-RQ-01 residual.

Locale and role removals or negations that were silently ignored (or removed the wrong thing)
are applied, or become an open question; a role name that is also an entity name is asked
about. Commands are parsed for real, in Arabic and English, against the upgrade fixture
specification or the real specification of the reference command. Controls keep working.
"""
import json
import pathlib
import unittest

from engineering_os import requirements as rq

ROOT = pathlib.Path(__file__).resolve().parents[1]
PM_COMMAND = "ابنِ نظامًا جديدًا لإدارة المشاريع"


def fixture():
    return json.loads((ROOT / "tests/fixtures/upgrade/taskapp/gaie-spec.json").read_text(encoding="utf-8"))


def questions(spec):
    return [question["id"] for question in spec["open_questions"]]


def role_ids(spec):
    return [role["id"] for role in spec["roles"]]


def entity_names(spec):
    return [entity["name"] for entity in spec["entities"]]


def breaking(old, new):
    return sorted({item["kind"] for item in rq.diff_specs(old, new)["breaking"]})


class LocaleWordingTests(unittest.TestCase):
    """Every wording of the recheck PoC names the locale; a negation in a change asks, a removal applies."""

    def test_negating_a_locale_of_an_existing_system_asks_the_owner(self):
        base = fixture()
        self.assertEqual(base["locales"], ["ar", "en"])
        for command in ("طور نظام إدارة المهام لا نريد الإنجليزية", "طور نظام إدارة المهام من غير الإنجليزية",
                        "طور نظام إدارة المهام لا نحتاج اللغة الإنجليزية", "طور نظام إدارة المهام والإنجليزية غير مطلوبة",
                        "Upgrade the task management system; english is not needed",
                        "upgrade the task management system, we dont need english",
                        "upgrade the task management system and the English interface is not required"):
            with self.subTest(command):
                spec = rq.parse(command, base=base)
                self.assertEqual((spec["locales"], questions(spec)), (["ar", "en"], ["locale_removal:en"]))
                self.assertEqual(rq.refine(spec, {"locale_removal:en": "remove"})["locales"], ["ar"])
                self.assertEqual(rq.refine(spec, {"locale_removal:en": "keep"})["locales"], ["ar", "en"])

    def test_removing_a_locale_of_an_existing_system_is_applied_and_breaking(self):
        base = fixture()
        for command, left in (("طور نظام إدارة المهام وإزالة اللغة الإنجليزية", ["ar"]),
                              ("طور نظام إدارة المهام وحذف العربية", ["en"]),
                              ("upgrade the task management system and remove the en locale", ["ar"]),
                              ("upgrade the task management system and remove the ar locale", ["en"]),
                              ("upgrade the task management system and stop supporting english", ["ar"]),
                              ("upgrade the task management system and discontinue arabic", ["en"])):
            with self.subTest(command):
                spec = rq.parse(command, base=base)
                self.assertEqual((spec["locales"], questions(spec)), (left, []))
                self.assertEqual(breaking(base, spec), ["locale-removed"])

    def test_a_new_system_without_a_locale_does_not_get_it(self):
        for command, left in (("ابنِ نظامًا جديدًا لإدارة المشاريع لا نريد اللغة العربية", ["en"]),
                              ("ابنِ نظامًا جديدًا لإدارة المشاريع من غير الإنجليزية", ["ar"]),
                              ("ابنِ نظامًا جديدًا لإدارة المشاريع والإنجليزية غير مطلوبة", ["ar"]),
                              ("build a new project management system; arabic is not required", ["en"]),
                              ("build a new project management system, we dont need english", ["ar"]),
                              ("build a new project management system and stop supporting arabic", ["en"])):
            with self.subTest(command):
                spec = rq.parse(command)
                self.assertEqual((spec["locales"], questions(spec)), (left, []))
                self.assertIn(f"excluded:locale-{({'ar', 'en'} - set(left)).pop()}", {a["id"] for a in spec["assumptions"]})

    def test_language_words_that_name_something_else_change_no_locale(self):
        base = fixture()
        for command in ("upgrade the task management system; english titles are not needed",
                        "upgrade the task management system and stop tasks from being deleted",
                        "طور نظام إدارة المهام وحذف المهام المكتملة"):
            with self.subTest(command):
                spec = rq.parse(command, base=base)
                self.assertEqual(spec["locales"], ["ar", "en"])
                self.assertNotIn("locale_removal:en", questions(spec))
        plain = rq.parse("Build a new project management system")
        for command in ("build a new project management system with an english title field",
                        "build a new project management system where tasks have no arabic title"):
            with self.subTest(command):
                spec = rq.parse(command)
                self.assertEqual((spec["locales"], questions(spec)), (plain["locales"], []))


class RoleWordingTests(unittest.TestCase):
    """Role names after a removal or negation: labels count, the role word decides, an entity is never removed instead."""

    @classmethod
    def setUpClass(cls):
        cls.pm = rq.parse(PM_COMMAND)

    def test_negating_the_project_manager_asks_like_without_managers(self):
        for command in ("طور نظام إدارة المشاريع بدون مدير المشروع", "upgrade the project management system without managers",
                        "upgrade the project management system without the project manager",
                        "upgrade the project management system; the manager role is not needed"):
            with self.subTest(command):
                spec = rq.parse(command, base=self.pm)
                self.assertEqual((role_ids(spec), questions(spec)), (role_ids(self.pm), ["role_removal:manager"]))
                self.assertEqual(entity_names(spec), entity_names(self.pm), "the Project entity is untouched")
        removed = rq.refine(rq.parse("طور نظام إدارة المشاريع بدون مدير المشروع", base=self.pm), {"role_removal:manager": "remove"})
        self.assertEqual((role_ids(removed), entity_names(removed)), (["admin", "member"], entity_names(self.pm)))

    def test_removing_the_member_role_removes_the_role_not_the_entity(self):
        for command, role in (("طور نظام إدارة المشاريع وأزل دور العضو", "member"),
                              ("طور نظام إدارة المشاريع واحذف دور العضو", "member"),
                              ("طور نظام إدارة المشاريع وإزالة دور المدير", "manager"),
                              ("upgrade the project management system and remove project managers", "manager"),
                              ("upgrade the project management system and stop the member role", "member")):
            with self.subTest(command):
                spec = rq.parse(command, base=self.pm)
                self.assertEqual((role_ids(spec), questions(spec)), ([r for r in role_ids(self.pm) if r != role], []))
                self.assertEqual(entity_names(spec), entity_names(self.pm))
                self.assertEqual(breaking(self.pm, spec), ["role-removed"])

    def test_a_new_system_without_the_project_manager_does_not_get_the_role(self):
        for command in ("ابنِ نظامًا جديدًا لإدارة المشاريع بدون مدير المشروع",
                        "build a new project management system without the project manager"):
            with self.subTest(command):
                spec = rq.parse(command)
                self.assertEqual((role_ids(spec), questions(spec)), (["admin", "member"], []))
                self.assertEqual(entity_names(spec), entity_names(self.pm))

    def test_a_name_of_both_a_role_and_an_entity_is_asked_about(self):
        for command in ("upgrade the project management system and remove members",
                        "upgrade the project management system and remove team members",
                        "upgrade the project management system without members"):
            with self.subTest(command):
                spec = rq.parse(command, base=self.pm)
                self.assertEqual((role_ids(spec), entity_names(spec), questions(spec)),
                                 (role_ids(self.pm), entity_names(self.pm), ["role_or_entity:member"]))
                self.assertFalse(rq.is_ready(spec))
                self.assertEqual(spec["open_questions"][0]["choices"], ["role", "entity"])
        spec = rq.parse("upgrade the project management system and remove members", base=self.pm)
        as_role = rq.refine(spec, {"role_or_entity:member": "role"})
        self.assertEqual((role_ids(as_role), entity_names(as_role), questions(as_role)),
                         (["admin", "manager"], entity_names(self.pm), []))
        as_entity = rq.refine(spec, {"role_or_entity:member": "entity"})
        self.assertEqual((role_ids(as_entity), questions(as_entity)), (role_ids(self.pm), []))
        self.assertNotIn("Member", entity_names(as_entity))
        new = rq.parse("build a new project management system without members")
        self.assertEqual(questions(new), ["role_or_entity:member"])

    def test_entity_and_unrelated_wordings_keep_their_meaning(self):
        for command, gone in (("upgrade the project management system and remove the member entity", "Member"),
                              ("طور نظام إدارة المشاريع واحذف المعالم", "Milestone"),
                              ("upgrade the project management system and remove the milestones", "Milestone")):
            with self.subTest(command):
                spec = rq.parse(command, base=self.pm)
                self.assertEqual((role_ids(spec), questions(spec)), (role_ids(self.pm), []))
                self.assertNotIn(gone, entity_names(spec))
        for command in ("upgrade the project management system, members can delete their own tasks",
                        "upgrade the project management system and remove the auditor role"):
            with self.subTest(command):
                spec = rq.parse(command, base=self.pm)
                self.assertEqual((role_ids(spec), entity_names(spec), questions(spec)),
                                 (role_ids(self.pm), entity_names(self.pm), []))
        kept = rq.parse("build a project management system without manager approval")
        self.assertEqual((role_ids(kept), questions(kept)), (["admin", "manager", "member"], []))


TASK_UP, TASK_UP_AR = "upgrade the task management system ", "طور نظام إدارة المهام "
PM_UP, PM_UP_AR = "upgrade the project management system ", "طور نظام إدارة المشاريع "
PM_NEW_AR = "ابنِ نظامًا جديدًا لإدارة المشاريع "
# recheck-build-2 (W2-RQ-01 residual): the reviewer's 29 removal phrasings (SP/work/recheck-build-2/rq-new.txt,
# 17 of them silently ignored on 7db2a2f) plus the isolating probes it names. (base, command, kind, name,
# outcome): "applied" removes the name with no question, "asked" leaves it and asks kind_removal:name.
RQ_NEW = (
    ("task", TASK_UP + "and get rid of english", "locale", "en", "applied"),
    ("task", TASK_UP + "; we no longer need english", "locale", "en", "asked"),
    ("task", TASK_UP + "and take out the english translation", "locale", "en", "applied"),
    ("task", TASK_UP + "and eliminate english", "locale", "en", "applied"),
    ("task", TASK_UP + "and don't support english anymore", "locale", "en", "asked"),
    ("task", TASK_UP + "and disable english", "locale", "en", "applied"),
    ("task", TASK_UP + ", english should be removed", "locale", "en", "applied"),
    ("task", TASK_UP + "and remove the arabic language and keep english", "locale", "ar", "applied"),
    ("task", TASK_UP_AR + "واستبعد الإنجليزية", "locale", "en", "applied"),
    ("task", TASK_UP_AR + "وألغِ اللغة الإنجليزية", "locale", "en", "applied"),
    ("task", TASK_UP_AR + "ولا داعي للإنجليزية", "locale", "en", "asked"),
    ("task", TASK_UP_AR + "والإنجليزية غير مطلوبة", "locale", "en", "asked"),
    ("task", TASK_UP_AR + "وتخلص من الإنجليزية", "locale", "en", "applied"),
    ("task", TASK_UP_AR + "وأوقف دعم اللغة الإنجليزية", "locale", "en", "applied"),
    ("task", TASK_UP_AR + "وشيل الإنجليزي", "locale", "en", "applied"),
    ("task", TASK_UP_AR + "ما نحتاج العربية", "locale", "ar", "asked"),
    ("new", "build a new project management system, arabic only, no english", "locale", "en", "applied"),
    ("new", PM_NEW_AR + "ما نبي الإنجليزي", "locale", "en", "applied"),
    ("new", PM_NEW_AR + "ولا نحتاج اللغة الإنجليزية", "locale", "en", "applied"),
    ("pm", PM_UP + "and get rid of the manager role", "role", "manager", "applied"),
    ("pm", PM_UP + "; managers are no longer needed", "role", "manager", "asked"),
    ("pm", PM_UP + "and eliminate the member role", "role", "member", "applied"),
    ("pm", PM_UP + "and we don't need the manager role anymore", "role", "manager", "asked"),
    ("pm", PM_UP_AR + "وألغِ دور المدير", "role", "manager", "applied"),
    ("pm", PM_UP_AR + "وتخلص من دور مدير المشروع", "role", "manager", "applied"),
    ("pm", PM_UP_AR + "ولا نحتاج دور العضو", "role", "member", "asked"),
    ("pm", PM_UP_AR + "واحذف المديرين", "role", "manager", "applied"),
    ("pm", PM_UP_AR + "وإزالة دور عضو الفريق", "role", "member", "applied"),
    ("pm", PM_UP_AR + "ودور المدير غير مطلوب", "role", "manager", "asked"),
)
RQ_PROBES = (
    ("task", TASK_UP_AR + "ولا نريد الإنجليزية", "locale", "en", "asked"),
    ("task", TASK_UP_AR + "ولا نحتاج الإنجليزية", "locale", "en", "asked"),
    ("task", TASK_UP_AR + "وإلغاء اللغة الإنجليزية", "locale", "en", "applied"),
    ("task", TASK_UP + ", and no english please", "locale", "en", "asked"),
    ("new", PM_NEW_AR + "ولا نريد اللغة الإنجليزية", "locale", "en", "applied"),
    ("new", PM_NEW_AR + "وإلغاء اللغة الإنجليزية", "locale", "en", "applied"),
    ("pm", PM_UP_AR + "بدون المديرين", "role", "manager", "asked"),
    ("pm", PM_UP_AR + "ولا نريد دور العضو", "role", "member", "asked"),
    ("pm", PM_UP_AR + "وإلغاء دور المدير", "role", "manager", "applied"),
    ("pm", PM_UP_AR + "وألغ دور المدير", "role", "manager", "applied"),
    ("pm", PM_UP_AR + "ودور المدير غير مطلوبة", "role", "manager", "asked"),
)
# The reviewer's 8 controls: nothing is removed and nothing is asked.
RQ_CONTROLS = (
    ("task", TASK_UP + "and fix the english labels without removing anything"),
    ("task", TASK_UP_AR + "وأصلح الترجمة الإنجليزية ولا تحذف شيئا"),
    ("pm", PM_UP + "so the manager role can remove members"),
    ("pm", PM_UP_AR + "بحيث يستطيع المدير حذف الأعضاء"),
    ("pm", PM_UP + "and remove the export permission from the manager role"),
    ("pm", PM_UP_AR + "وأزل صلاحية التصدير من دور المدير"),
    ("pm", PM_UP_AR + "بدون موافقة المدير"),
    ("pm", PM_UP + ": members no longer need approval from the manager"),
)


class RemovalPhrasingRecheck2Tests(unittest.TestCase):
    """No locale or role removal of the reviewer's table is silently dropped; the controls stay unchanged."""

    @classmethod
    def setUpClass(cls):
        cls.bases = {"task": fixture(), "pm": rq.parse(PM_COMMAND), "new": None}

    def parse(self, base, command):
        return rq.parse(command, base=self.bases[base]) if self.bases[base] else rq.parse(command)

    @staticmethod
    def names(spec, kind):
        return spec["locales"] if kind == "locale" else role_ids(spec)

    def check(self, rows):
        for base, command, kind, name, outcome in rows:
            with self.subTest(command):
                before = self.bases[base] or rq.parse(PM_COMMAND)
                spec = self.parse(base, command)
                self.assertEqual(entity_names(spec), entity_names(before), "no entity is removed instead")
                if outcome == "applied":
                    self.assertEqual((self.names(spec, kind), questions(spec)),
                                     ([n for n in self.names(before, kind) if n != name], []))
                    if self.bases[base]:
                        self.assertEqual(breaking(before, spec), [kind + "-removed"])
                else:
                    question = f"{kind}_removal:{name}"
                    self.assertEqual((self.names(spec, kind), questions(spec)), (self.names(before, kind), [question]))
                    self.assertNotIn(name, self.names(rq.refine(spec, {question: "remove"}), kind))
                    self.assertEqual(self.names(rq.refine(spec, {question: "keep"}), kind), self.names(before, kind))

    def test_the_29_phrasings_are_applied_or_asked(self):
        self.assertEqual(len(RQ_NEW), 29)
        self.check(RQ_NEW)

    def test_conjunction_joined_and_plural_probes_are_applied_or_asked(self):
        self.check(RQ_PROBES)

    def test_the_8_controls_remove_and_ask_nothing(self):
        for base, command in RQ_CONTROLS:
            with self.subTest(command):
                before = self.bases[base]
                spec = self.parse(base, command)
                self.assertEqual((spec["locales"], role_ids(spec), entity_names(spec), questions(spec)),
                                 (before["locales"], role_ids(before), entity_names(before), []))

    def test_every_clitic_reading_of_the_router_is_used(self):
        from engineering_os import gaie_router
        for token, reading in (("ولا", "لا"), ("والغاء", "الغاء"), ("والغ", "الغ"), ("المديرين", "مدير")):
            with self.subTest(token):
                self.assertLessEqual(gaie_router._forms(token), rq._removal_variants(token))
                self.assertIn(reading, rq._removal_variants(token))


class UnresolvedRemovalCueTests(unittest.TestCase):
    """A removal cue next to a locale or role name that no rule resolves is asked about, never ignored;
    wordings that keep the name, or name something else, still change nothing."""

    @classmethod
    def setUpClass(cls):
        cls.task, cls.pm = fixture(), rq.parse(PM_COMMAND)

    def test_unresolved_cues_become_the_removal_question(self):
        for base, command, question in (
                (self.task, TASK_UP + "and remove completely english", "locale_removal:en"),
                (self.task, TASK_UP + "and we need to remove english", "locale_removal:en"),
                (self.task, TASK_UP_AR + "ويجب حذف الإنجليزية", "locale_removal:en"),
                (self.task, TASK_UP + "; english can be removed", "locale_removal:en"),
                (self.task, TASK_UP + "and remove the old english", "locale_removal:en"),
                (self.task, TASK_UP + "; we don't really need english", "locale_removal:en"),
                (self.task, TASK_UP_AR + "والإنجليزية لا نحتاجها", "locale_removal:en"),
                (self.task, TASK_UP_AR + "والإنجليزية لا داعي لها", "locale_removal:en"),
                (self.pm, PM_UP + "and we need to remove the manager role", "role_removal:manager"),
                (self.pm, PM_UP_AR + "ونريد إزالة دور المدير", "role_removal:manager")):
            with self.subTest(command):
                spec = rq.parse(command, base=base)
                self.assertEqual(questions(spec), [question])
                self.assertEqual((spec["locales"], role_ids(spec)), (base["locales"], role_ids(base)))
                kind, name = question.split("_removal:")
                removed = rq.refine(spec, {question: "remove"})
                self.assertNotIn(name, removed["locales"] if kind == "locale" else role_ids(removed))
        for command, question in ((PM_NEW_AR + "ونريد حذف الإنجليزية", "locale_removal:en"),
                                  ("build a new project management system and we need to remove the manager role",
                                   "role_removal:manager")):
            with self.subTest(command):
                spec = rq.parse(command)
                self.assertEqual(questions(spec), [question])
                self.assertFalse(rq.is_ready(spec))

    def test_keep_wordings_and_other_objects_change_and_ask_nothing(self):
        for base, command in (
                (self.task, TASK_UP_AR + "ولا نريد حذف الإنجليزية"),
                (self.task, TASK_UP + "and we don't want to remove english"),
                (self.task, TASK_UP + "and don't remove english"),
                (self.task, TASK_UP + "; english should not be removed"),
                (self.task, TASK_UP + "without changing english"),
                (self.task, TASK_UP_AR + "دون المساس بالإنجليزية"),
                (self.task, TASK_UP + "and remove the english typos"),
                (self.task, TASK_UP_AR + "واحذف الأخطاء الإملائية في الإنجليزية"),
                (self.task, TASK_UP + "and fix english"),
                (self.pm, PM_UP + "and don't touch the manager role"),
                (self.pm, PM_UP + "and don't change the manager role"),
                (self.pm, PM_UP + "and remove the manager approval step"),
                (self.pm, PM_UP_AR + "واحذف موافقة المدير"),
                (self.pm, PM_UP_AR + "ولا نريد تقارير المدير"),
                (self.pm, PM_UP_AR + "وألغ صلاحية الحذف من المدير"),
                (self.pm, PM_UP + "; we don't want reports for managers"),
                (self.pm, PM_UP + "and let managers delete members")):
            with self.subTest(command):
                spec = rq.parse(command, base=base)
                self.assertEqual((spec["locales"], role_ids(spec), entity_names(spec), questions(spec)),
                                 (base["locales"], role_ids(base), entity_names(base), []))

    def test_a_negated_role_the_spec_lacks_is_not_added(self):
        for command in (PM_UP_AR + "ولا نحتاج دور المدقق", PM_NEW_AR + "ولا نحتاج دور المدقق",
                        "build a new project management system without auditors"):
            with self.subTest(command):
                spec = rq.parse(command, base=self.pm) if command.startswith(PM_UP_AR) else rq.parse(command)
                self.assertEqual((role_ids(spec), questions(spec)), (role_ids(self.pm), []))
        for command in (PM_UP_AR + "وأضف دور المدقق", PM_UP + "and add the auditor role"):
            with self.subTest(command):
                self.assertIn("auditor", role_ids(rq.parse(command, base=self.pm)))


if __name__ == "__main__":
    unittest.main()
