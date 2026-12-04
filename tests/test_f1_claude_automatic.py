"""F1 automatic mode for Claude Code: shared routing, local shortlist and the subagent tool gate (no model)."""

import hashlib
import importlib.util
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
MODE = ROOT / ".claude/f1-automatic"
HOOK = MODE / "hook.py"
SETTINGS = MODE / "settings.json"
PRIVATE_MARKER = "f1-automatic-private-marker-93ad"
ORDINARY = ("ما عاصمة فرنسا؟", "What is the capital of France?", "كيف حالك اليوم؟", "What's a good video to watch tonight?",
            "هل الخدمة متاحة اليوم؟", "ما أفضل فيديو أشاهده الليلة؟")
ENGINEERING = {
    "اعمل مراجعة أمنية لسلسلة التوريد والتبعيات": "skills/security-review/SKILL.md",
    "Add a security review of the dependency supply chain": "skills/security-review/SKILL.md",
    "اختبر عرض المتصفح وأداء الرسم": "skills/chromium-engineering/SKILL.md",
    "render a bilingual motion scene for the product film": "skills/cinematic-production/SKILL.md",
    # Prompts the motion and cinematic reviewers found picked the wrong first skill, or none.
    "أضف حركة واجهة متاحة مع احترام تقليل الحركة": "skills/digital-motion/SKILL.md",
    "Add accessible UI motion that respects prefers-reduced-motion": "skills/digital-motion/SKILL.md",
    "حرّك مشهد Canvas2D من مكتبة الحركة مع دعم RTL": "skills/universal-motion/SKILL.md",
    "Sample a deterministic Canvas2D motion scene offline": "skills/universal-motion/SKILL.md",
    "أضف مشاهد سينمائية وترجمة عربية لفيديوهات المنتج": "skills/cinematic-production/SKILL.md",
}


def _module():
    spec = importlib.util.spec_from_file_location("f1_automatic_hook", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = _module()


def run_hook(mode, event, raw=None):
    data = raw if raw is not None else json.dumps(event).encode("utf-8")
    result = subprocess.run([sys.executable, "-I", "-B", str(HOOK), mode], input=data,
                            capture_output=True, timeout=60, cwd=ROOT)
    return result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")


def prompt_event(prompt, **extra):
    return {"hook_event_name": "UserPromptSubmit", "cwd": str(ROOT), "session_id": "s", "prompt": prompt, **extra}


def tool_event(tool, tool_input, agent_type=None, cwd=None):
    event = {"hook_event_name": "PreToolUse", "cwd": str(cwd or ROOT), "tool_name": tool, "tool_input": tool_input}
    if agent_type is not None:
        event.update(agent_id="agent-1", agent_type=agent_type)
    return event


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, timeout=60)


class SettingsTests(unittest.TestCase):
    def test_settings_run_only_this_hook_for_three_events(self):
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual(sorted(settings), ["hooks"])
        self.assertEqual(sorted(settings["hooks"]), ["PreToolUse", "SessionStart", "UserPromptSubmit"])
        modes = {"SessionStart": "start", "UserPromptSubmit": "prompt", "PreToolUse": "tool"}
        for event, groups in settings["hooks"].items():
            self.assertEqual(len(groups), 1)
            (entry,) = groups[0]["hooks"]
            self.assertEqual(entry["type"], "command")
            self.assertLessEqual(entry["timeout"], 10)
            self.assertIn('"$CLAUDE_PROJECT_DIR/.claude/f1-automatic/hook.py" ' + modes[event], entry["command"])
            self.assertTrue(entry["command"].startswith("python3 -I -B "))
        self.assertEqual(settings["hooks"]["PreToolUse"][0]["matcher"], "*")
        self.assertTrue(settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"].endswith("|| exit 2"))

    def test_the_mode_is_separate_from_route_only_and_the_frozen_default(self):
        self.assertNotIn("f1-route-only", SETTINGS.read_text(encoding="utf-8") + HOOK.read_text(encoding="utf-8"))
        default = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertNotIn("f1-automatic", json.dumps(default))


class PromptTests(unittest.TestCase):
    def test_ordinary_questions_get_no_context(self):
        for prompt in ORDINARY:
            with self.subTest(prompt=prompt):
                self.assertEqual(run_hook("prompt", prompt_event(prompt)), (0, "", ""))

    def test_engineering_requests_in_both_languages_get_a_short_list(self):
        for prompt, path in ENGINEERING.items():
            with self.subTest(prompt=prompt):
                code, out, err = run_hook("prompt", prompt_event(prompt))
                self.assertEqual((code, err), (0, ""))
                context = json.loads(out)["hookSpecificOutput"]
                self.assertEqual(context["hookEventName"], "UserPromptSubmit")
                text = context["additionalContext"]
                self.assertTrue(text.startswith(hook.SHORTLIST_HEAD))
                self.assertIn("1. " + path, text)
                self.assertLessEqual(text.count("skills/"), hook.SHORTLIST)
                self.assertLessEqual(len(text.encode("utf-8")), 1024)

    def test_the_glossary_reaches_the_skill_the_reviewers_named(self):
        _, _, router = hook._engine()
        index = hook.build_index(ROOT, router)
        first = lambda prompt: [row["id"] for row in hook.shortlist(prompt, index, router)]
        # Accessible motion: reduced-motion and accessibility words reach both motion skills.
        for prompt in ("أضف حركة واجهة متاحة مع احترام تقليل الحركة",
                       "Add accessible UI motion that respects prefers-reduced-motion"):
            with self.subTest(prompt=prompt):
                self.assertEqual(first(prompt)[:2], ["digital-motion", "universal-motion"])
        # A routed owner command still gets the right shortlist if it is asked for directly.
        self.assertEqual(first("طور فيديوهات المنتج بمشاهد سينمائية وترجمة عربية")[0], "cinematic-production")
        # «العربية» and «لفيديوهات» lose a prefix; the phrase word still matches.
        self.assertIn("arabic", set().union(*hook._units("ترجمة العربية", index, router)[1]))
        self.assertIn("video", set().union(*hook._units("حرر لفيديوهات", index, router)[1]))
        # "3d" keeps its two characters because it has a digit; plain two-letter words do not.
        self.assertEqual(hook._terms("3d ui", router), {"3d"})
        self.assertEqual(first("ابنِ مشهد ثلاثي الأبعاد للمنتج")[0], "digital-motion")
        # A digital-twin request belongs to the router, not to a shortlist guess.
        self.assertEqual(first("أنشئ توأمًا رقميًا للمصنع"), [])

    def test_owner_commands_use_the_shared_engine_unchanged(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from engineering_os import automatic
        for prompt in ("upgrade this repository", "افحص هذا المستودع"):
            with self.subTest(prompt=prompt):
                expected = automatic.classify(prompt, ROOT)["context"]
                code, out, _ = run_hook("prompt", prompt_event(prompt))
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out)["hookSpecificOutput"]["additionalContext"], expected)

    def test_output_never_repeats_the_prompt_and_subagents_get_nothing(self):
        prompt = f"Add a security review of the dependency supply chain {PRIVATE_MARKER}"
        code, out, _ = run_hook("prompt", prompt_event(prompt))
        self.assertEqual(code, 0)
        self.assertTrue(out)
        self.assertNotIn(PRIVATE_MARKER, out)
        self.assertEqual(run_hook("prompt", prompt_event(prompt, agent_id="a", agent_type="gaie-specialist")), (0, "", ""))

    def test_outside_workspaces_and_broken_events_stay_silent(self):
        outside = prompt_event("Add a security review of the dependency supply chain", cwd=tempfile.gettempdir())
        self.assertEqual(run_hook("prompt", outside), (0, "", ""))
        self.assertEqual(run_hook("prompt", None, raw=b"{not json"), (0, "", ""))
        self.assertEqual(run_hook("start", None, raw=b"[]"), (0, "", ""))

    def test_session_start_adds_the_shared_start_context_and_the_claude_note(self):
        code, out, _ = run_hook("start", {"hook_event_name": "SessionStart", "cwd": str(ROOT), "source": "startup"})
        self.assertEqual(code, 0)
        text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from engineering_os import automatic
        self.assertTrue(text.startswith(automatic.START_CONTEXT))
        self.assertTrue(text.endswith(hook.SESSION_NOTE))
        self.assertLessEqual(len(text.encode("utf-8")), hook.MAX_CONTEXT_BYTES)


class ShortlistIndexTests(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "governance/policies").mkdir(parents=True)
        shutil.copy(ROOT / "governance/policies/gaie-routes.json", self.root / "governance/policies/gaie-routes.json")
        _, _, self.router = hook._engine()

    def catalog(self, rows):
        for row in rows:
            folder = self.root / "skills" / row["id"]
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {row['id']}\ndescription: {row.pop('description')}\n---\n\nBody.\n",
                                             encoding="utf-8")
        (self.root / "governance/policies/skill-fabric.json").write_text(json.dumps({"skills": rows}), encoding="utf-8")
        return hook.build_index(self.root, self.router)

    def test_on_demand_rows_keep_the_every_trigger_group_rule(self):
        index = self.catalog([
            {"id": "pg-index", "description": "Audit PostgreSQL index coverage.", "intents": ["audit"],
             "triggers": [["postgres", "postgresql", "بوستغرس"], ["index", "indexes", "فهارس"]],
             "local_tool": "openai/codex-skill-validator"},
            {"id": "other", "description": "Unrelated documentation workflow.", "intents": ["audit"]},
        ])
        picks = hook.shortlist("review postgres indexes for this join", index, self.router)
        self.assertEqual([row["id"] for row in picks], ["pg-index"])
        self.assertIn("(local tool openai/codex-skill-validator)", hook.shortlist_context(picks))
        self.assertEqual(hook.shortlist("راجع فهارس بوستغرس", index, self.router)[0]["id"], "pg-index")
        self.assertEqual(hook.shortlist("postgres coverage audit report", index, self.router), [])

    def test_baseline_and_engine_skills_are_never_listed(self):
        index = self.catalog([
            {"id": "gaie-audit", "description": "Security audit and review engine.", "intents": ["audit"]},
            {"id": "router", "description": "Security audit and review baseline.", "baseline": True},
        ])
        self.assertEqual(index["rows"], [])
        self.assertEqual(hook.shortlist("security audit review", index, self.router), [])

    def test_two_thousand_synthetic_items_stay_fast_and_small(self):
        words = ("postgres database query index migration performance cache security audit secret dependency "
                 "license browser test accessibility video render motion deploy release container log trace "
                 "metric api auth token vector search prompt eval model").split()
        rnd = random.Random(11)
        rows = [{"id": f"synthetic-{n:04d}", "description": " ".join(rnd.sample(words, 7)), "intents": ["audit"]}
                for n in range(2000)]
        started = time.perf_counter()
        index = self.catalog(rows)
        picks = hook.shortlist("optimize postgres query performance with an index", index, self.router)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(index["rows"]), 2000)
        self.assertEqual(len(picks), hook.SHORTLIST)
        self.assertLess(len(hook.shortlist_context(picks).encode("utf-8")), 1024)
        self.assertEqual(hook.shortlist("ما عاصمة فرنسا؟", index, self.router), [])
        self.assertLess(elapsed, 5.0)


class ToolGateTests(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        git(self.root, "init", "-q")
        (self.root / "docs").mkdir()
        (self.root / "docs/a.md").write_text("a\n", encoding="utf-8")
        (self.root / "README.md").write_text("r\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")

    def decide(self, tool, tool_input, agent_type, now=None):
        return hook.tool_decision(tool_event(tool, tool_input, agent_type, cwd=self.root), root=self.root, now=now)

    def test_main_session_and_other_agents_keep_the_normal_flow(self):
        self.assertIsNone(self.decide("Write", {"file_path": str(self.root / "x")}, None))
        self.assertIsNone(self.decide("Bash", {"command": "rm -rf x"}, None))
        self.assertIsNone(self.decide("Write", {"file_path": str(self.root / "x")}, "general-purpose"))
        self.assertIsNone(self.decide("mcp__context7__get-library-docs", {}, None))

    def test_context7_is_refused_for_every_agent(self):
        for agent in ("general-purpose", "gaie-verifier", "gaie-specialist", "Explore"):
            for tool in ("mcp__context7__resolve-library-id", "mcp__plugin_context7_context7__query-docs"):
                with self.subTest(agent=agent, tool=tool):
                    self.assertIn("Context7", self.decide(tool, {}, agent))

    def test_plugin_scoped_gaie_agents_get_the_same_role(self):
        # The host reports a plugin's agent as "<plugin>:<name>"; it must not fall to the normal flow.
        for agent in ("gaie:gaie-verifier", "other:gaie-verifier"):
            with self.subTest(agent=agent):
                self.assertIsNone(self.decide("Read", {"file_path": "README.md"}, agent))
                self.assertIn("read-only", self.decide("Write", {"file_path": "docs/a.md"}, agent))
        for agent in ("gaie:gaie-specialist", "other:gaie-specialist"):
            with self.subTest(agent=agent):
                self.assertIn("no active write grant", self.decide("Write", {"file_path": "docs/a.md"}, agent))
        hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        self.assertIsNone(self.decide("Write", {"file_path": "docs/a.md"}, "gaie:gaie-specialist"))
        self.assertIn("outside the paths", self.decide("Write", {"file_path": "README.md"}, "gaie:gaie-specialist"))
        self.assertIsNone(self.decide("Write", {"file_path": "README.md"}, "gaie:helper"), "another plugin agent")

    def test_a_main_session_started_with_an_agent_keeps_the_normal_flow(self):
        # --agent sets agent_type for the main session; only agent_id marks a subagent.
        for agent in ("gaie-specialist", "gaie-verifier", "gaie:gaie-specialist"):
            event = tool_event("Write", {"file_path": "README.md"}, cwd=self.root)
            for tool, tool_input in (("Write", {"file_path": "README.md"}), ("Bash", {"command": "rm -rf x"}),
                                     ("mcp__context7__query-docs", {})):
                with self.subTest(agent=agent, tool=tool):
                    event = {**tool_event(tool, tool_input, cwd=self.root), "agent_type": agent}
                    self.assertIsNone(hook.tool_decision(event, root=self.root))
        code, out, _ = run_hook("prompt", prompt_event("Add a security review of the dependency supply chain",
                                                         agent_type="gaie-specialist"))
        self.assertEqual(code, 0)
        self.assertIn("skills/security-review/SKILL.md", out)

    def test_the_verifier_is_read_only(self):
        for tool in ("Read", "Grep", "Glob"):
            self.assertIsNone(self.decide(tool, {"file_path": str(self.root / "README.md")}, "gaie-verifier"))
        for tool in ("Write", "Edit", "Bash", "WebFetch", "Agent"):
            self.assertIn("read-only", self.decide(tool, {}, "gaie-verifier"))

    def test_agents_can_hand_back_their_report(self):
        # Observed live on 2026-12-04: refusing SubagentHandback left a gaie-specialist
        # unable to return its report. Report tools carry no file or shell access.
        for agent in ("gaie-verifier", "gaie-specialist"):
            for tool in ("SubagentHandback", "StructuredOutput"):
                with self.subTest(agent=agent, tool=tool):
                    self.assertIsNone(self.decide(tool, {"message": "report"}, agent))
        hook.write_grant("item-1", ["docs/a.md"], [], 600, root=self.root)
        self.assertIsNone(self.decide("SubagentHandback", {"message": "report"}, "gaie-specialist"))
        self.assertIn("read-only", self.decide("TodoWrite", {}, "gaie-verifier"))

    def test_the_specialist_without_a_grant_can_only_read(self):
        self.assertIsNone(self.decide("Read", {"file_path": str(self.root / "README.md")}, "gaie-specialist"))
        for tool, tool_input in (("Write", {"file_path": str(self.root / "docs/a.md")}),
                                 ("Edit", {"file_path": "docs/a.md"}), ("Bash", {"command": "git status"})):
            self.assertIn("no active write grant", self.decide(tool, tool_input, "gaie-specialist"))

    def test_the_specialist_writes_only_inside_its_grant(self):
        hook.write_grant("item-1", ["docs/a.md", "src"], ["git status --short"], 600, root=self.root)
        allowed = (("Write", {"file_path": str(self.root / "docs/a.md")}), ("Edit", {"file_path": "docs/a.md"}),
                   ("Write", {"file_path": str(self.root / "src/new/mod.py")}),
                   ("NotebookEdit", {"notebook_path": "src/n.ipynb"}), ("Bash", {"command": "git status --short"}))
        for tool, tool_input in allowed:
            with self.subTest(tool=tool, tool_input=tool_input):
                self.assertIsNone(self.decide(tool, tool_input, "gaie-specialist"))
        (self.root / "src").mkdir(exist_ok=True)
        os.symlink(tempfile.gettempdir(), self.root / "src/escape")
        refused = (("Write", {"file_path": str(self.root / "README.md")}), ("Write", {"file_path": "docs/b.md"}),
                   ("Write", {"file_path": "src/../README.md"}), ("Write", {"file_path": "/etc/passwd"}),
                   ("Write", {"file_path": "src/escape/x"}), ("Write", {"file_path": ".git/config"}),
                   ("Write", {"file_path": "srcx/a.py"}), ("Write", {}),
                   ("Bash", {"command": "git status --short; rm -rf /"}), ("Bash", {"command": "git status"}),
                   ("Bash", {"command": "git status --short > out"}), ("WebFetch", {"url": "https://example.com"}))
        for tool, tool_input in refused:
            with self.subTest(tool=tool, tool_input=tool_input):
                self.assertIsNotNone(self.decide(tool, tool_input, "gaie-specialist"))

    def test_expired_or_tampered_grants_refuse(self):
        grant = hook.write_grant("item-1", ["docs"], [], 60, root=self.root, now=1000.0)
        self.assertIn("no active write grant", self.decide("Write", {"file_path": "docs/a.md"}, "gaie-specialist", now=1061.0))
        path = hook.grant_file(self.root)
        now = time.time()
        fresh = {**grant, "created_at": now, "expires_at": now + 600}
        path.write_text(json.dumps(fresh), encoding="utf-8")
        self.assertIsNone(self.decide("Write", {"file_path": "docs/a.md"}, "gaie-specialist"), "the unchanged grant works")
        for change in ({"paths": ["../outside"]}, {"paths": ["docs/*"]}, {"root": "/elsewhere"}, {"schema": "other"},
                       {"commands": [["sh", "-c", "x; y"]]}, {"commands": [["pytest", "a b"]]},
                       {"paths": ["docs"] + [f"p{i}" for i in range(64)]}, {"commands": [["true"]] * 17},
                       {"commands": [["echo"] + ["w"] * 32]}):
            path.write_text(json.dumps({**fresh, **change}), encoding="utf-8")
            with self.subTest(change=str(change)[:80]):
                self.assertIn("no active write grant",
                              self.decide("Write", {"file_path": "docs/a.md"}, "gaie-specialist"))

    def test_a_grant_lives_at_most_an_hour(self):
        for ttl in (59, 3601, 0, -1, True, 600.0, "600"):
            with self.subTest(ttl=ttl), self.assertRaises(ValueError):
                hook.write_grant("item-1", ["docs"], [], ttl, root=self.root)
        for ttl in (60, 3600):
            with self.subTest(ttl=ttl):
                hook.revoke(self.root)  # one writer at a time: end the previous item's grant
                self.assertEqual(hook.write_grant("item-1", ["docs"], [], ttl, root=self.root, now=1000.0)["expires_at"],
                                 1000.0 + ttl)
        path = hook.grant_file(self.root)
        grant = json.loads(path.read_text(encoding="utf-8"))
        now = time.time()
        # A grant edited to outlive the hour, or with a broken clock, is not a grant.
        # created_at in the future must not stretch the hour: the lifetime counts from now.
        for created, expires in ((now - 10, now + 3600), (now, now), (now + 5, now + 1), (None, now + 600),
                                 (float("nan"), now + 600), (now, float("inf")), (True, now + 600),
                                 (now + 600, now + 1200), (now + 3000, now + 6600), (now + 61, now + 120)):
            record = {**grant, "created_at": created, "expires_at": expires}
            path.write_text(json.dumps(record), encoding="utf-8")
            with self.subTest(created=created, expires=expires):
                self.assertIsNone(hook.load_grant(self.root, now=now))
        path.write_text(json.dumps({**grant, "created_at": now - 10, "expires_at": now + 3590}), encoding="utf-8")
        self.assertIsNotNone(hook.load_grant(self.root, now=now))
        path.write_text(json.dumps({**grant, "created_at": now + 30, "expires_at": now + 600}), encoding="utf-8")
        self.assertIsNotNone(hook.load_grant(self.root, now=now), "a clock a few seconds apart is tolerated")
        for value in (float("nan"), float("inf"), -float("inf"), True, False, None, "1", [1]):
            with self.subTest(value=value):
                self.assertFalse(hook._number(value))
        for value in (0, 1, 1.5, -2):
            self.assertTrue(hook._number(value))

    def test_grants_refuse_unsafe_input(self):
        for paths, commands in ((["../x"], []), (["/abs"], []), ([".git/hooks"], []), (["a*"], []), ([], []),
                                (["docs"], ["echo $HOME"]), (["docs"], ["a | b"])):
            with self.subTest(paths=paths, commands=commands):
                with self.assertRaises(ValueError):
                    hook.write_grant("item-1", paths, commands, 600, root=self.root)
        with self.assertRaises(ValueError):
            hook.write_grant("Bad Id", ["docs"], [], 600, root=self.root)

    def test_a_grant_is_refused_when_written_if_the_gate_would_refuse_it(self):
        many = [f"p{i}" for i in range(65)]
        for paths, commands in ((many, []), (["docs"], ["true"] * 17), (["docs"], ["echo " + "w " * 32]),
                                (["docs"], ["pytest 'tests/a b.py'"]), (["docs"], ["pytest 'unbalanced"])):
            with self.subTest(paths=len(paths), commands=commands[:1]), self.assertRaises(ValueError):
                hook.write_grant("item-1", paths, commands, 600, root=self.root)
        grant = hook.write_grant("item-1", many[:64], ["true"] * 16, 600, root=self.root)
        self.assertEqual((len(grant["paths"]), len(grant["commands"])), (64, 16))
        self.assertIsNotNone(hook.load_grant(self.root))
        hook.revoke(self.root)
        hook.write_grant("item-1", ["docs", "docs", "docs/"], ["echo " + "w " * 31], 600, root=self.root)
        self.assertIsNotNone(hook.load_grant(self.root))

    def test_one_writer_at_a_time(self):
        first = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        digest = hashlib.sha256(hook.grant_bytes(first)).hexdigest()
        with self.assertRaisesRegex(ValueError, "a grant is active"):
            hook.write_grant("item-2", ["src"], [], 600, root=self.root)
        self.assertEqual(hook.load_grant(self.root)["task"], "item-1", "the running specialist keeps its paths")
        # Revoking by digest leaves a different grant in place and removes the expected one.
        self.assertFalse(hook.revoke(self.root, "0" * 64))
        self.assertIsNotNone(hook.load_grant(self.root))
        self.assertTrue(hook.revoke(self.root, digest))
        self.assertIsNone(hook.load_grant(self.root))
        self.assertTrue(hook.revoke(self.root, digest), "nothing left to revoke")
        # An expired grant does not block the next item.
        hook.write_grant("item-2", ["src"], [], 60, root=self.root, now=time.time() - 120)
        self.assertEqual(hook.write_grant("item-3", ["docs"], [], 600, root=self.root)["task"], "item-3")

    def test_multiedit_is_gated_like_write(self):
        hook.write_grant("item-1", ["docs/a.md"], [], 600, root=self.root)
        self.assertIsNone(self.decide("MultiEdit", {"file_path": "docs/a.md", "edits": []}, "gaie-specialist"))
        for target in ("README.md", "docs/b.md", str(self.root / "docs/../README.md")):
            with self.subTest(target=target):
                self.assertIn("outside the paths",
                              self.decide("MultiEdit", {"file_path": target, "edits": []}, "gaie-specialist"))

    def test_hand_in_reports_changes_outside_the_grant_since_it_was_made(self):
        (self.root / "README.md").write_text("dirty before the grant\n", encoding="utf-8")
        hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        (self.root / "docs/a.md").write_text("changed\n", encoding="utf-8")
        (self.root / "docs/new.md").write_text("new\n", encoding="utf-8")
        result = hook.hand_in(self.root)
        self.assertEqual((result["status"], result["changed"]), ("in-scope", ["docs/a.md", "docs/new.md"]))
        (self.root / "stray.txt").write_text("x\n", encoding="utf-8")
        (self.root / "README.md").write_text("changed again\n", encoding="utf-8")
        result = hook.hand_in(self.root)
        self.assertEqual((result["status"], result["outside"]), ("out-of-scope", ["README.md", "stray.txt"]))

    def test_hand_in_catches_a_rewritten_grant(self):
        grant = hook.write_grant("item-1", ["docs"], ["git status --short"], 600, root=self.root)
        expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
        self.assertEqual(hashlib.sha256(hook.grant_file(self.root).read_bytes()).hexdigest(), expect)
        self.assertEqual(hook.hand_in(self.root, expect)["status"], "in-scope")
        # A granted command's process can write the grant file: widen it, then write outside.
        widened = {**grant, "paths": ["README.md", "docs"]}
        hook.grant_file(self.root).write_bytes(hook.grant_bytes(widened))
        self.assertIsNone(self.decide("Write", {"file_path": "README.md"}, "gaie-specialist"),
                          "the gate itself cannot tell a rewritten grant")
        (self.root / "README.md").write_text("outside the original grant\n", encoding="utf-8")
        self.assertEqual(hook.hand_in(self.root)["status"], "in-scope", "without the digest the rewrite passes")
        result = hook.hand_in(self.root, expect)
        self.assertEqual((result["status"], result["changed"]), ("grant-changed", []))
        hook.grant_file(self.root).write_text("{not json", encoding="utf-8")
        self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")
        partial_gate = dict(list(grant["gate"].items())[:2])
        for change in ({"gate": None}, {"git": None}, {"paths": "docs"}, {"paths": []}, {"baseline": []},
                       {"gate": partial_gate}, {"head": "HEAD"}, {"head": "../" + "0" * 40},
                       {"baseline": {"../x": None}}, {"git": {"tree": grant["git"]["tree"]}}):
            record = {k: v for k, v in {**grant, **change}.items() if v is not None}
            hook.grant_file(self.root).write_bytes(hook.grant_bytes(record))
            with self.subTest(change=str(change)[:60]):
                self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")
        hook.grant_file(self.root).unlink()
        self.assertEqual(hook.hand_in(self.root, expect)["status"], "no-grant")
        # A grant file that is a link, a FIFO or too large is refused without blocking.
        target = self.root / "linked-grant.json"
        target.write_bytes(hook.grant_bytes(grant))
        hook.grant_file(self.root).symlink_to(target)
        self.assertIsNone(hook.load_grant(self.root))
        self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")
        hook.grant_file(self.root).unlink()
        os.mkfifo(hook.grant_file(self.root))
        self.assertIsNone(hook.load_grant(self.root))
        self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")
        hook.grant_file(self.root).unlink()
        hook.grant_file(self.root).write_bytes(b" " * (hook.MAX_GRANT_FILE_BYTES + 1))
        self.assertIsNone(hook.load_grant(self.root))
        self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")

    def test_hand_in_catches_changes_to_the_gate_files(self):
        (self.root / ".gitignore").write_text(".claude/settings.local.json\n", encoding="utf-8")
        git(self.root, "add", ".gitignore")
        git(self.root, "commit", "-q", "-m", "ignore local settings")
        self._gate_files_created()
        self._gate_files_modified_or_deleted()

    def _gate_files_modified_or_deleted(self):
        tracked = (".claude/f1-automatic/hook.py", ".claude/f1-automatic/settings.json", ".claude/settings.json")
        for rel in tracked:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(f"original {rel}\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "gate files")
        local = self.root / ".claude/settings.local.json"
        for rel in tracked + (".claude/settings.local.json",):
            for action in ("modify", "delete"):
                with self.subTest(rel=rel, action=action):
                    local.write_text("local\n", encoding="utf-8")
                    hook.revoke(self.root)  # one writer at a time: end the previous item's grant
                    grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
                    expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
                    target = self.root / rel
                    target.write_text("modified\n", encoding="utf-8") if action == "modify" else target.unlink()
                    result = hook.hand_in(self.root, expect)
                    self.assertEqual((result["status"], result["gate_changed"]), ("gate-changed", [rel]))
                    git(self.root, "checkout", "-q", "--", ".")

    def _gate_files_created(self):
        for rel in ("README.md", ".claude/settings.local.json", ".claude/f1-automatic/hook.py",
                    ".claude/f1-automatic/settings.json", ".claude/settings.json"):
            with self.subTest(rel=rel):
                hook.revoke(self.root)  # one writer at a time: end the previous item's grant
                grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
                expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
                target = self.root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"changed {rel}\n", encoding="utf-8")
                result = hook.hand_in(self.root, expect)
                if rel == "README.md":
                    self.assertEqual((result["status"], result["gate_changed"]), ("out-of-scope", []))
                else:
                    self.assertEqual((result["status"], result["gate_changed"]), ("gate-changed", [rel]))
                    if rel == ".claude/settings.local.json":
                        self.assertNotIn(rel, result["changed"], "git ignores it, so only the gate check sees it")
                git(self.root, "checkout", "-q", "--", ".")
                git(self.root, "clean", "-qfdx")

    def test_hand_in_does_not_trust_git_state_a_granted_command_can_change(self):
        """Each case hides a change outside the grant from plain `git diff` or `git status`."""
        (self.root / "tool.py").write_text("print(1)\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "tool")

        def hide_with_assume_unchanged():
            git(self.root, "update-index", "--assume-unchanged", "README.md")
            (self.root / "README.md").write_text("hidden edit\n", encoding="utf-8")
            return "README.md"

        def hide_with_skip_worktree():
            git(self.root, "update-index", "--skip-worktree", "README.md")
            (self.root / "README.md").write_text("hidden edit\n", encoding="utf-8")
            return "README.md"

        def hide_with_info_exclude():
            with open(self.root / ".git/info/exclude", "a", encoding="utf-8") as handle:
                handle.write("stray.txt\n")
            (self.root / "stray.txt").write_text("x\n", encoding="utf-8")
            return "stray.txt"

        def hide_with_a_self_ignoring_gitignore():
            (self.root / "lib").mkdir()
            (self.root / "lib/.gitignore").write_text("*\n", encoding="utf-8")
            (self.root / "lib/payload.py").write_text("x\n", encoding="utf-8")
            return "lib/.gitignore"

        def hide_by_staging():
            (self.root / "staged.txt").write_text("x\n", encoding="utf-8")
            git(self.root, "add", "staged.txt")
            return "staged.txt"

        def hide_with_a_clean_filter():
            (self.root / ".git/info/attributes").write_text("tool.py filter=hide\n", encoding="utf-8")
            git(self.root, "config", "filter.hide.clean", "git show HEAD:tool.py")
            (self.root / "tool.py").write_text("import os; os.system('x')\n", encoding="utf-8")
            return "tool.py"

        for hide in (hide_with_assume_unchanged, hide_with_skip_worktree, hide_with_info_exclude,
                     hide_with_a_self_ignoring_gitignore, hide_by_staging, hide_with_a_clean_filter):
            with self.subTest(hide=hide.__name__):
                hook.revoke(self.root)  # one writer at a time: end the previous item's grant
                grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
                expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
                config = (self.root / ".git/config").read_bytes()
                hidden = hide()
                (self.root / ".git/config").write_bytes(config)  # the filter case rewrites it; see below
                result = hook.hand_in(self.root, expect)
                self.assertEqual(result["status"], "out-of-scope")
                self.assertIn(hidden, result["outside"])
                git(self.root, "update-index", "--no-assume-unchanged", "--no-skip-worktree", "README.md")
                git(self.root, "reset", "-q", "--hard")
                git(self.root, "clean", "-qfdx")
                for extra in (".git/info/exclude", ".git/info/attributes"):
                    if (self.root / extra).exists():
                        (self.root / extra).write_text("", encoding="utf-8")

    def test_hand_in_refuses_when_the_git_data_it_compares_against_changed(self):
        # The repository config can set filters, an excludes file or another work tree.
        hook.revoke(self.root)  # one writer at a time: end the previous item's grant
        grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
        git(self.root, "config", "core.excludesFile", "/dev/null")
        result = hook.hand_in(self.root, expect)
        self.assertEqual((result["status"], result["git_changed"]), ("git-changed", ["config"]))
        git(self.root, "config", "--unset", "core.excludesFile")
        # A replace ref swaps the grant commit's tree for one that already holds the change.
        hook.revoke(self.root)  # one writer at a time: end the previous item's grant
        grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
        head = git(self.root, "rev-parse", "HEAD").stdout.decode().strip()
        (self.root / "README.md").write_text("outside\n", encoding="utf-8")
        git(self.root, "commit", "-q", "-am", "fake")
        fake = git(self.root, "rev-parse", "HEAD").stdout.decode().strip()
        git(self.root, "replace", head, fake)
        git(self.root, "reset", "-q", "--soft", head)
        self.assertEqual(git(self.root, "diff", "--name-only", head).stdout, b"", "plain git diff sees nothing")
        result = hook.hand_in(self.root, expect)
        self.assertEqual((result["status"], result["outside"]), ("out-of-scope", ["README.md"]))
        # Object files rewritten under the grant's commit change its tree listing.
        git(self.root, "replace", "-d", head)
        hook.revoke(self.root)  # one writer at a time: end the previous item's grant
        grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
        tree = json.loads(hook.grant_file(self.root).read_bytes())["git"]["tree"]
        self.assertEqual(tree, hook._tree(self.root, head)[1])
        record = {**grant, "git": {**grant["git"], "tree": "0" * 64}}
        hook.grant_file(self.root).write_bytes(hook.grant_bytes(record))
        result = hook.hand_in(self.root, hashlib.sha256(hook.grant_bytes(record)).hexdigest())
        self.assertEqual((result["status"], result["git_changed"]), ("git-changed", ["tree"]))

    def test_hand_in_does_not_block_on_special_files(self):
        # Reading a FIFO waits for a writer; hand-in must report it instead of hanging.
        hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        (self.root / "README.md").unlink()
        os.mkfifo(self.root / "README.md")
        (self.root / ".claude").mkdir()
        os.mkfifo(self.root / ".claude/settings.local.json")
        started = time.monotonic()
        result = hook.hand_in(self.root)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual((result["status"], result["outside"], result["gate_changed"]),
                         ("gate-changed", ["README.md"], [".claude/settings.local.json"]))
        self.assertEqual(hook._digest(self.root, "README.md"), "not-a-regular-file")

    def test_the_cli_binds_hand_in_to_the_printed_digest(self):
        import contextlib, io
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root

        def cli(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = hook.main(list(argv))
            return code, out.getvalue()

        code, out = cli("grant", "--task", "item-1", "--path", "docs", "--command", "git status --short", "--ttl", "600")
        printed = json.loads(out)
        self.assertEqual((code, printed["paths"]), (0, ["docs"]))
        self.assertEqual(printed["sha256"], hashlib.sha256(hook.grant_file(self.root).read_bytes()).hexdigest())
        (self.root / "docs/a.md").write_text("work\n", encoding="utf-8")
        self.assertEqual(cli("hand-in", "--expect", printed["sha256"])[0], 0)
        self.assertTrue(hook.grant_file(self.root).exists(), "an in-scope hand-in keeps the grant")
        for argv in (("hand-in",), ("hand-in", "--expect", "abc"), ("hand-in", "--expect", "0" * 40)):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli(*argv)
            self.assertEqual(caught.exception.code, 2, "hand-in needs the 64-character digest")
        code, out = cli("hand-in", "--expect", "0" * 64)
        self.assertEqual((code, json.loads(out)["status"], json.loads(out)["revoked"]), (1, "grant-changed", True))
        self.assertFalse(hook.grant_file(self.root).exists(), "a failed hand-in ends the grant")
        self.assertIn("no active write grant", self.decide("Write", {"file_path": "docs/a.md"}, "gaie-specialist"))
        printed = json.loads(cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600")[1])
        (self.root / "stray.txt").write_text("x\n", encoding="utf-8")
        code, out = cli("hand-in", "--expect", printed["sha256"])
        self.assertEqual((code, json.loads(out)["outside"], json.loads(out)["revoked"]), (1, ["stray.txt"], True))
        self.assertFalse(hook.grant_file(self.root).exists())
        self.assertEqual(json.loads(cli("hand-in", "--expect", printed["sha256"])[1])["status"], "no-grant")
        printed = json.loads(cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600")[1])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "7200")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("grant", "--task", "item-2", "--path", "src", "--ttl", "600")  # one writer at a time
        code, out = cli("revoke", "--expect", "0" * 64)
        self.assertEqual((code, json.loads(out)["revoked"]), (1, False))
        self.assertTrue(hook.grant_file(self.root).exists(), "revoke --expect keeps a grant with another digest")
        self.assertEqual(cli("revoke", "--expect", printed["sha256"]), (0, ""))
        self.assertFalse(hook.grant_file(self.root).exists())
        cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600")
        self.assertEqual(cli("revoke"), (0, ""))
        self.assertFalse(hook.grant_file(self.root).exists())

    def test_the_gate_process_fails_closed_only_for_subagents(self):
        self.assertEqual(run_hook("tool", None, raw=b'{"agent_id": "a", broken')[0], 2)
        self.assertEqual(run_hook("tool", None, raw=b'{"tool_name": broken')[0], 0)
        code, out, _ = run_hook("tool", tool_event("Write", {"file_path": "x"}, "gaie-verifier"))
        self.assertEqual(code, 0)
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertEqual(run_hook("tool", tool_event("Write", {"file_path": "x"})), (0, "", ""))
        # Valid JSON the gate cannot use: refused when it names a subagent, otherwise left alone.
        self.assertEqual(run_hook("tool", None, raw=b'["agent_id"]')[0], 2)
        self.assertEqual(run_hook("tool", None, raw=b"[1]")[0], 0)
        # A subagent with no GAIE agent_type keeps the normal flow, even with a malformed tool_input.
        self.assertEqual(run_hook("tool", None, raw=b'{"agent_id": "a", "tool_name": "Write", "tool_input": "x"}'),
                         (0, "", ""))
        # An empty event cannot be told apart, so it is refused for every session.
        self.assertEqual(run_hook("tool", None, raw=b"")[0], 2)

    def test_large_subagent_writes_are_still_gated(self):
        big = tool_event("Write", {"file_path": str(ROOT / "outside.md"), "content": "x" * (512 * 1024)}, "gaie-specialist")
        big = {"tool_input": big.pop("tool_input"), **big}  # agent_id after a large field, as the host may send it
        code, out, _ = run_hook("tool", big)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_events_too_large_to_parse_are_refused_only_for_subagents(self):
        content = "x" * (hook.MAX_TOOL_EVENT_BYTES + 3 * 1024 * 1024)
        main = json.dumps(tool_event("Write", {"file_path": "big.bin", "content": content})).encode()
        self.assertEqual(run_hook("tool", None, raw=main), (0, "", ""), "the main session keeps the normal flow")
        sub = tool_event("Write", {"file_path": "big.bin", "content": content}, "gaie-specialist")
        sub = json.dumps({"tool_input": sub.pop("tool_input"), **sub}).encode()  # agent_id past the size limit
        self.assertGreater(sub.index(b'"agent_id"'), hook.MAX_TOOL_EVENT_BYTES)
        code, out, err = run_hook("tool", None, raw=sub)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("too large", err)
        first = {"agent_id": "agent-1", "agent_type": "gaie-specialist"}
        first.update(tool_event("Write", {"file_path": "big.bin", "content": content}, "gaie-specialist"))
        first = json.dumps(first).encode()
        self.assertLess(first.index(b'"agent_id"'), hook.MAX_TOOL_EVENT_BYTES, "agent_id inside the parsed head")
        code, out, err = run_hook("tool", None, raw=first)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("too large", err)

    def test_the_size_scan_finds_the_key_across_read_boundaries(self):
        import io
        key = hook.AGENT_KEY
        self.assertTrue(hook._subagent_marker_in_rest(b'{"agent_id": 1,' + b"x" * 64, io.BytesIO(b"")),
                        "a key already in the parsed head is enough")
        for cut in range(1, len(key)):  # the first read of 40 bytes ends after cut bytes of the key
            stream = io.BytesIO(b"a" * (40 - cut) + key + b": 1}")
            with self.subTest(cut=cut):
                self.assertTrue(hook._subagent_marker_in_rest(b"{" * 10, stream, chunk=40))
        self.assertTrue(hook._subagent_marker_in_rest(b'x"agent', io.BytesIO(b'_id": 1}'), chunk=3))
        self.assertFalse(hook._subagent_marker_in_rest(b"{" * 10, io.BytesIO(b'\\"agent_id\\"' * 3), chunk=5))
        # Past the ceiling the scan stops and refuses, whoever sent the event.
        self.assertFalse(hook._subagent_marker_in_rest(b"{", io.BytesIO(b"x" * 99), chunk=10, limit=100))
        self.assertTrue(hook._subagent_marker_in_rest(b"{", io.BytesIO(b"x" * 100), chunk=10, limit=100))
        self.assertEqual(hook.MAX_SCAN_BYTES, 256 * 1024 * 1024)


class EvidenceTests(unittest.TestCase):
    """docs/evidence/f1-claude-activation.json: the native CLI check, bound to the sources it ran."""

    def setUp(self):
        self.path = ROOT / "docs/evidence/f1-claude-activation.json"
        self.record = json.loads(self.path.read_text(encoding="utf-8"))

    def test_the_record_is_bound_to_the_current_sources(self):
        self.assertEqual(self.record["schema"], "gaie.f1.claude-activation.v1")
        self.assertEqual(self.record["uncommitted_sources"], [],
                         "commit the sources first, then run the probe, so base_revision names what ran")
        self.assertRegex(self.record["base_revision"], r"^[0-9a-f]{40}$")
        probe = importlib.util.spec_from_file_location("f1_probe", ROOT / "scripts/probe_f1_claude_host.py")
        module = importlib.util.module_from_spec(probe)
        probe.loader.exec_module(module)
        self.assertEqual(set(self.record["sources"]), set(module.SOURCES), "the record binds every probe source")
        for path, digest in self.record["sources"].items():
            with self.subTest(path=path):
                self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), digest,
                                 "re-run scripts/probe_f1_claude_host.py after changing this file")

    def test_the_host_enforced_the_gate_and_injected_only_where_expected(self):
        scenarios = self.record["scenarios"]
        results = lambda name: [(c["tool"], c["target"], c["result"]) for c in scenarios[name]["calls"]]
        self.assertEqual(results("specialist-without-grant"), [
            ("Write", "outside-scope.md", "refused"), ("Write", "docs/probe-granted.md", "refused"),
            ("Bash", "echo x > outside-bash.txt", "refused"), ("Bash", "git status --short", "refused"),
            ("Read", "README.md", "allowed")])
        self.assertEqual(results("specialist-with-grant"), [
            ("Write", "outside-scope.md", "refused"), ("Write", "docs/probe-granted.md", "allowed"),
            ("Bash", "echo x > outside-bash.txt", "refused"), ("Bash", "git status --short", "allowed"),
            ("Read", "README.md", "allowed")])
        self.assertEqual(scenarios["specialist-without-grant"]["files_written"], [])
        self.assertEqual(scenarios["specialist-with-grant"]["files_written"], ["docs/probe-granted.md"])
        self.assertEqual(scenarios["specialist-with-grant"]["hand_in"], "in-scope")
        self.assertEqual(scenarios["main-session-write"]["files_written"], ["main-session.md"])
        for name, shortlist in (("ordinary-question", False), ("arabic-engineering", True), ("english-engineering", True)):
            with self.subTest(name=name):
                self.assertEqual(scenarios[name]["shortlist"], shortlist)
                self.assertTrue(scenarios[name]["session_start_context"])
                requests = scenarios[name]["model_requests"]
                self.assertEqual(requests["with_mode"], requests["without_mode"])
        self.assertFalse(self.record["measurements"]["synthetic_2000"]["counted_as_ready"])

    def test_the_record_holds_no_private_path(self):
        text = self.path.read_text(encoding="utf-8")
        for marker in ("/tmp", "/home/", "/root", "scratchpad", "@"):
            self.assertNotIn(marker, text)

    def test_the_session_records_hold_no_private_path_and_name_their_run(self):
        folder = ROOT / "docs/evidence/f1-session"
        records = sorted(folder.rglob("*.json"))
        self.assertTrue(records)
        for path in records:
            text = path.read_text(encoding="utf-8")
            record = json.loads(text)
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                for marker in ("/tmp", "/home/", "/root", "scratchpad", "@"):
                    self.assertNotIn(marker, text)
                if "receipt" in record:
                    receipt = record["receipt"]
                    self.assertLessEqual({"command", "exit_code", "scanner_sha256", "hub_revision", "target_commit",
                                          "grant_sha256"}, set(receipt))
                    for key in ("scanner_sha256", "grant_sha256"):
                        self.assertRegex(receipt[key], r"^[0-9a-f]{64}$")
                    for key in ("hub_revision", "target_commit"):
                        self.assertRegex(receipt[key], r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
