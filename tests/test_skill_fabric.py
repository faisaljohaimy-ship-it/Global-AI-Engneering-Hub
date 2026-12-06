"""Unified skill fabric coverage, selection and evidence-boundary tests."""

import json
import pathlib
import tempfile
import unittest
from unittest import mock

from engineering_os import gaie_router, skill_fabric


ROOT = pathlib.Path(__file__).resolve().parents[1]


class SkillFabricTests(unittest.TestCase):
    def test_on_demand_index_refuses_duplicate_ids_and_ambiguous_matches(self):
        from engineering_os.on_demand import Index

        first = {"id": "first", "triggers": [["audit"], ["database"]], "intents": ["audit"]}
        second = {"id": "second", "triggers": [["audit"], ["skill"]], "intents": ["audit"]}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            Index([first, first])
        lookup = Index([first, second])
        self.assertIsNone(lookup.select(["audit", "database", "skill"], "audit"))
        self.assertEqual(lookup.select(["audit", "database"], "audit"), first)
        self.assertIsNone(lookup.select(["audit", "database"], "repair"))

    def test_policy_covers_every_canonical_skill_exactly_once(self):
        policy, _ = skill_fabric.load()
        canonical = sorted(path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual(sorted(row["id"] for row in policy["skills"]), canonical)
        self.assertEqual(len(canonical), 167)

    def test_local_tool_accepts_a_repository_underscore_and_refuses_extra_segments(self):
        policy, skill_root = skill_fabric.load()
        row = next(row for row in policy["skills"] if row["id"] == "inspect-ai-mock-scoring-review")
        self.assertEqual(row["local_tool"], "UKGovernmentBEIS/inspect_ai")
        with tempfile.TemporaryDirectory() as temporary:
            path = pathlib.Path(temporary) / "skill-fabric.json"
            with mock.patch.object(skill_fabric, "_paths", return_value=(path, skill_root)):
                for invalid in ("UKGovernmentBEIS/../inspect_ai", "UKGovernmentBEIS/inspect_ai/other"):
                    with self.subTest(tool=invalid):
                        row["local_tool"] = invalid
                        path.write_text(json.dumps(policy))
                        with self.assertRaisesRegex(skill_fabric.SkillFabricError, "invalid local tool"):
                            skill_fabric.load()

    def test_every_intent_has_complete_non_executing_accounting(self):
        for intent in skill_fabric.load()[0]["intents"]:
            with self.subTest(intent=intent):
                result = skill_fabric.plan(intent, scope="comprehensive")
                names = [row["skill"] for bucket in ("selected", "not_applicable") for row in result[bucket]]
                self.assertEqual(len(names), len(set(names)))
                self.assertEqual(len(names), result["catalog_count"])
                self.assertTrue(result["coverage_complete"] and result["ready"])
                self.assertFalse(result["selection_is_execution"])
                self.assertTrue(all(row["executed"] is False for bucket in ("selected", "not_applicable") for row in result[bucket]))

    def test_focus_keeps_domain_selection_bounded(self):
        database = skill_fabric.plan("upgrade", ["database"], "focused")
        selected = {row["skill"] for row in database["selected"]}
        self.assertIn("system-builder", selected)
        self.assertIn("saas-platform", selected)
        self.assertNotIn("cinematic-production", selected)
        self.assertNotIn("universal-motion", selected)

    def test_read_only_audits_exclude_skills_requiring_execution(self):
        cases = (
            ("افحص سديد", []),
            ("audit Sadeed AI", ["ai"]),
            ("audit Sadeed performance", ["performance"]),
        )
        execution_skills = {
            "nextgen-intelligence", "engineering-mock-bridge",
            "chromium-engineering", "headroom-context-engineering",
        }
        env = {"GAIE_HOME": "/tmp/gaie-skill-fabric-tests"}
        for request, focus in cases:
            with self.subTest(request=request):
                route = gaie_router.route(request, environ=env)
                self.assertTrue(route["read_only"])
                self.assertEqual(route["focus"], focus)
                plan = route["skill_plan"]
                selected = {row["skill"] for row in plan["selected"]}
                not_applicable = {row["skill"] for row in plan["not_applicable"]}
                self.assertIn("gaie-audit", selected)
                self.assertTrue(execution_skills <= not_applicable)
                self.assertTrue(execution_skills.isdisjoint(selected))

    def test_comprehensive_upgrade_selects_cross_layer_skills(self):
        result = skill_fabric.plan("upgrade", scope="comprehensive")
        selected = {row["skill"] for row in result["selected"]}
        self.assertTrue({
            "gaie-master-router", "gaie-upgrade", "system-builder", "ai-integration",
            "security-review", "engineering-sdk", "chromium-engineering",
            "digital-motion", "universal-motion", "ultra-context-optimization"
        } <= selected)

    def test_clarification_uses_only_the_safe_baseline(self):
        result = skill_fabric.plan()
        self.assertEqual(
            [row["skill"] for row in result["selected"]],
            ["gaie-master-router", "hub-capabilities", "priority-capability-selection"],
        )

    def test_registered_pack_layout_uses_its_project_skill_directory(self):
        engine = pathlib.Path("/srv/product/.engineering/gaie")
        with mock.patch.object(skill_fabric, "HERE", engine):
            policy, skill_root = skill_fabric._paths()
        self.assertEqual(policy, engine / "skill-fabric.json")
        self.assertEqual(skill_root, pathlib.Path("/srv/product/.claude/skills"))

    def test_missing_selected_skill_is_a_blocker(self):
        original = pathlib.Path.is_file

        def missing(path):
            if pathlib.Path(path).as_posix().endswith("/gaie-release/SKILL.md"):
                return False
            return original(path)

        with mock.patch.object(pathlib.Path, "is_file", missing):
            result = skill_fabric.plan("release")
        self.assertFalse(result["ready"])
        self.assertEqual(result["blockers"], ["selected skill is unavailable: gaie-release"])

    def test_symlinked_selected_skill_is_not_available(self):
        original = pathlib.Path.is_symlink

        def linked(path):
            return pathlib.Path(path).as_posix().endswith("/gaie-release/SKILL.md") or original(path)

        with mock.patch.object(pathlib.Path, "is_symlink", linked):
            result = skill_fabric.plan("release")
        self.assertFalse(result["ready"])
        selected = {row["skill"]: row for row in result["selected"]}
        self.assertFalse(selected["gaie-release"]["available"])
        self.assertEqual(result["blockers"], ["selected skill is unavailable: gaie-release"])

    def test_installed_policy_ignores_unrelated_host_skills(self):
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as temporary:
            project = pathlib.Path(temporary)
            engine = project / ".engineering/gaie"
            host_skills = project / ".claude/skills"
            engine.mkdir(parents=True)
            host_skills.mkdir(parents=True)
            shutil.copyfile(ROOT / "governance/policies/skill-fabric.json", engine / "skill-fabric.json")
            for name in ("registry.json", "priority-capability-packs.json"):
                shutil.copyfile(ROOT / "catalog" / name, engine / name)
            for name in (row["id"] for row in skill_fabric.load()[0]["skills"]):
                target = host_skills / name / "SKILL.md"
                target.parent.mkdir()
                target.write_text("reviewed fixture\n", encoding="utf-8")
            foreign = host_skills / "my-private-skill/SKILL.md"
            foreign.parent.mkdir()
            foreign.write_text("user owned\n", encoding="utf-8")
            with mock.patch.object(skill_fabric, "HERE", engine):
                plan = skill_fabric.plan("audit")
        self.assertTrue(plan["coverage_complete"] and plan["ready"])
        self.assertNotIn("my-private-skill", {row["skill"] for row in plan["selected"] + plan["not_applicable"]})

    def test_router_exposes_full_plan_and_compatible_selected_list(self):
        env = {"GAIE_HOME": "/tmp/gaie-skill-fabric-tests"}
        plan = gaie_router.route("طور سديد", environ=env)
        self.assertTrue(plan["skill_plan"]["coverage_complete"])
        self.assertEqual(plan["skills"], [
            {"skill": row["skill"], "available": row["available"]}
            for row in plan["skill_plan"]["selected"]
        ])
        unclear = gaie_router.route("سديد", environ=env)
        self.assertTrue(unclear["skill_plan"]["coverage_complete"])
        self.assertFalse(unclear["skill_plan"]["selection_is_execution"])

    def test_missing_skill_blocks_a_provisional_write_route(self):
        import tempfile

        original = pathlib.Path.is_file

        def missing(path):
            if pathlib.Path(path).as_posix().endswith("/gaie-build/SKILL.md"):
                return False
            return original(path)

        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(pathlib.Path, "is_file", missing):
            workspace = pathlib.Path(temporary)
            workspace.chmod(0o700)
            plan = gaie_router.route("build a new project management system", workspace_path=workspace)
        self.assertEqual(plan["decision"], "blocked")
        self.assertIn("selected skill is unavailable: gaie-build", plan["blockers"])


if __name__ == "__main__":
    unittest.main()

