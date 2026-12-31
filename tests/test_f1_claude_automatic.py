"""F1 automatic mode for Claude Code: shared routing, local shortlist and the subagent tool gate (no model)."""

import contextlib
import hashlib
import importlib.util
import io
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
            "هل الخدمة متاحة اليوم؟", "ما أفضل فيديو أشاهده الليلة؟",
            # Everyday words alone never make a shortlist (review finding M1).
            "ما أفضل الأفلام العربية؟", "ما أفضل منتج عربي؟", "هل المنتجات متاحة باللغة العربية؟",
            "هل تتوفر ترجمة عربية للفيلم؟", "What is the best Arabic product?", "Are the products available in Arabic?",
            # A catalog word is never prefix-stripped into a match (review finding L1).
            "هل يعمل الذكاء الاصطناعي ليل نهار؟", "كم سعر الكاش اليوم؟",
            # A trigger group named only by an everyday word adds nothing (second review, M5).
            "هل تجاوز المنتج العربي التوقعات؟",
            # One prompt word behind its own unit and two glossary groups counts once (third review).
            "هل تحب الأسلوب السينمائي؟",
            # An everyday word inside a glossary phrase («حركة متاحة») stands behind nothing (fourth review).
            "هل حركة المرور متاحة اليوم؟", "هل حركة القطار متاحة غدا؟")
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
    # On-demand skills still match on two specific words.
    "RTL layout has horizontal overflow at narrow viewport widths": "skills/rtl-viewport-overflow-review/SKILL.md",
    "تجاوز أفقي للمحتوى العربي عند عرض الشاشة الضيق": "skills/rtl-viewport-overflow-review/SKILL.md",
}
ALLOW = (0, "{}\n", "")  # hook.py's answer when it leaves a call to the normal permission flow
CUT_MARK = '\nif __name__ == "__main__":'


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
            self.assertIn('python3 -I -B "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/hook.py" ' + modes[event],
                          entry["command"])
        self.assertEqual(settings["hooks"]["PreToolUse"][0]["matcher"], "*")
        # A hook.py that cannot load must never block the main session: the advisory hooks
        # end in "|| exit 0". The gate passes hook.py's answer on only when it is a JSON
        # object; otherwise fallback.py decides, and its word "main-session" is the only
        # way through. Only when fallback.py cannot give it either is every call refused.
        for event in ("SessionStart", "UserPromptSubmit"):
            self.assertTrue(settings["hooks"][event][0]["hooks"][0]["command"].startswith("python3 -I -B "))
            self.assertTrue(settings["hooks"][event][0]["hooks"][0]["command"].endswith(" || exit 0"))
        self.assertEqual(settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
                         'o=$(python3 -I -B "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/hook.py" tool) && '
                         "case $o in '{'*) printf '%s\\n' \"$o\"; exit 0;; esac; "
                         'r=$(python3 -I -B "$CLAUDE_PROJECT_DIR/.claude/f1-automatic/fallback.py") && '
                         '[ "$r" = main-session ] && exit 0; '
                         "echo 'F1: the tool gate could not decide; the call is refused.' >&2; exit 2")

    def test_the_fallback_and_the_tool_map_are_gate_files_no_grant_may_name(self):
        for name in ("hook.py", "settings.json", "fallback.py", "tool-map.json"):
            self.assertIn(f".claude/f1-automatic/{name}", hook.GATE_FILES)
            self.assertTrue((MODE / name).is_file())
        # The fallback is standard library only and imports nothing from the checkout; it
        # runs as python3 -I, so its own folder is not on the import path either.
        source = (MODE / "fallback.py").read_text(encoding="utf-8")
        self.assertEqual([line for line in source.splitlines() if line.startswith(("import ", "from "))],
                         ["import json", "import sys"])
        self.assertLessEqual(len(source.splitlines()), 50)
        readme = (MODE / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"`fallback.py` ({len(source.splitlines())} lines of standard library)", readme,
                      "the README gives the fallback's current size")

    def test_the_mode_is_separate_from_route_only_and_the_frozen_default(self):
        self.assertNotIn("f1-route-only", SETTINGS.read_text(encoding="utf-8") + HOOK.read_text(encoding="utf-8"))
        default = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertNotIn("f1-automatic", json.dumps(default))

    def test_the_session_note_and_the_docs_run_the_grant_commands_isolated(self):
        readme = (MODE / "README.md").read_text(encoding="utf-8")
        for text in (hook.SESSION_NOTE, readme):
            for action in ("grant", "hand-in", "revoke"):
                with self.subTest(action=action):
                    self.assertIn(f"python3 -I -B .claude/f1-automatic/hook.py {action}", text)
        for text in (hook.SESSION_NOTE, hook.__doc__, readme):
            self.assertNotIn("python3 .claude/f1-automatic/hook.py", text, "the checkout's import path stays out")
        self.assertIn("python3 -I -B .claude/f1-automatic/hook.py", hook.__doc__)
        # The order: hand-in, then revoke, then the verifier.
        note = hook.SESSION_NOTE
        self.assertLess(note.index("hand-in --expect"), note.index("revoke --expect"))
        self.assertLess(note.index("revoke --expect"), note.index("gaie-verifier review"))


def run_command(command, project, data):
    """Run a configured hook command line as the host does: through sh, with CLAUDE_PROJECT_DIR set."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "CLAUDE_PROJECT_DIR": str(project)}
    result = subprocess.run(["sh", "-c", command], input=data, capture_output=True, timeout=60, env=env, cwd=project)
    return result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")


def _fallback():
    spec = importlib.util.spec_from_file_location("f1_automatic_fallback", MODE / "fallback.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FailureModeTests(unittest.TestCase):
    """The configured command lines, run as the host runs them, with hook.py working, broken or missing."""

    def setUp(self):
        self.project = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.project)
        shutil.copytree(MODE, self.project / ".claude/f1-automatic")
        self.commands = {event: groups[0]["hooks"][0]["command"]
                         for event, groups in json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"].items()}
        self.main = json.dumps(tool_event("Write", {"file_path": "x.md", "content": "x"})).encode()
        self.sub = json.dumps(tool_event("Write", {"file_path": "x.md"}, "gaie-specialist")).encode()
        self.other_sub = json.dumps(tool_event("Read", {"file_path": "x.md"}, "general-purpose")).encode()

    def gate(self, data):
        return run_command(self.commands["PreToolUse"], self.project, data)

    def break_file(self, name, how):
        path = self.project / ".claude/f1-automatic" / name
        shutil.copy(MODE / name, path)
        if how == "missing":
            path.unlink()
        elif how == "syntax":
            path.write_text("def broken(:\n", encoding="utf-8")
        elif how == "import":
            path.write_text("import no_such_module_f1_gate\n", encoding="utf-8")
        elif how == "half-written":
            path.write_bytes((MODE / name).read_bytes()[: (MODE / name).stat().st_size // 2])
        elif how == "empty":
            path.write_bytes(b"")  # a rewrite caught between truncate and write
        elif how == "cut":
            # Cut at a line boundary before the entry point: it still compiles, runs
            # nothing and exits 0 (second review, M1).
            text = (MODE / name).read_text(encoding="utf-8")
            path.write_text(text[:text.index(CUT_MARK) + 1], encoding="utf-8")
        elif how == "docstring":
            text = (MODE / name).read_text(encoding="utf-8")
            path.write_text(text[:text.index('"""', 3) + 3] + "\n", encoding="utf-8")

    def assert_denied(self, result, reason=None):
        code, out, _ = result
        self.assertEqual(code, 0)
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        if reason:
            self.assertIn(reason, decision["permissionDecisionReason"])

    def test_a_broken_hook_still_lets_the_main_session_run(self):
        for how in ("missing", "syntax", "import", "half-written", "empty", "cut", "docstring"):
            with self.subTest(how=how):
                self.break_file("hook.py", how)
                self.assertEqual(self.gate(self.main)[:2], (0, ""), "the main session keeps the normal flow")
                code, out, err = self.gate(self.sub)
                self.assertEqual((code, out), (2, ""), "a GAIE subagent is refused")
                self.assertIn("F1: hook.py failed to load", err)
                self.assertEqual(self.gate(self.other_sub)[0], 2, "no role can be read, so every subagent is refused")
                for event, data in (("UserPromptSubmit", prompt_event("upgrade this repository")),
                                    ("SessionStart", {"hook_event_name": "SessionStart", "cwd": str(self.project)})):
                    with self.subTest(event=event):
                        code, out, _ = run_command(self.commands[event], self.project, json.dumps(data).encode())
                        self.assertEqual((code, out), (0, ""), "a prompt is never blocked or erased")

    def test_a_working_hook_decides_every_call_with_exit_0(self):
        # fallback.py runs after any non-zero exit, when hook.py has already consumed the
        # event: a refusal by exit code would reach the fallback with nothing left to read.
        self.assertEqual(self.gate(self.main), ALLOW)
        self.assert_denied(self.gate(self.sub), "no active write grant")
        for raw in (b'{"agent_id": "a", broken', b"", b'["agent_id"]'):
            with self.subTest(raw=raw):
                self.assert_denied(self.gate(raw), "the tool gate failed")

    def test_a_broken_tool_map_refuses_subagents_and_never_the_main_session(self):
        for how in ("missing", "syntax", "half-written"):
            with self.subTest(how=how):
                self.break_file("tool-map.json", how)
                self.assertEqual(self.gate(self.main), ALLOW)
                self.assert_denied(self.gate(self.sub), "tool map")
                self.assert_denied(self.gate(self.other_sub), "tool map")

    def test_when_the_fallback_cannot_run_either_every_call_is_refused(self):
        for broken in ("syntax", "empty", "cut"):
            self.break_file("hook.py", broken)
            for how in ("missing", "syntax", "empty", "cut", "docstring"):
                with self.subTest(hook=broken, fallback=how):
                    self.break_file("fallback.py", how)
                    for data in (self.main, self.sub):
                        code, out, err = self.gate(data)
                        self.assertEqual((code, out), (2, ""))
                        self.assertIn("the tool gate could not decide", err)

    def test_only_a_json_object_from_hook_py_or_the_fallback_word_lets_a_call_through(self):
        hook_path = self.project / ".claude/f1-automatic/hook.py"
        for text, verdict in (("print('allow')\n", 2), ("import sys; sys.stdin.read(); print('{}')\n", 0),
                              ("print('')\n", 2), ("import sys; sys.exit(3)\n", 2)):
            with self.subTest(text=text):
                hook_path.write_text(text, encoding="utf-8")
                # Plain text is not a decision: the fallback refuses the subagent's call.
                self.assertEqual(self.gate(self.sub)[0], verdict)
        # A hook.py that reads the event and decides nothing (an older one, or settings.json
        # and hook.py from different commits) leaves nothing to read: every call is refused,
        # with its own message.
        hook_path.write_text("import sys; sys.stdin.read(); print('allow')\n", encoding="utf-8")
        for data in (self.main, self.sub):
            code, out, err = self.gate(data)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("F1: hook.py read the event and gave no decision", err)
        fallback = self.project / ".claude/f1-automatic/fallback.py"
        hook_path.write_text("", encoding="utf-8")
        fallback.write_text("print('pass')\n", encoding="utf-8")
        self.assertEqual(self.gate(self.main)[0], 2, "only the word main-session lets the fallback pass a call")

    def test_the_fallback_names_the_main_session_and_refuses_subagents_as_a_process(self):
        for data, expected, reason in ((self.main, (0, "main-session\n"), ""),
                                       (self.sub, (2, ""), "F1: hook.py failed to load"),
                                       (b"", (2, ""), "F1: hook.py read the event and gave no decision")):
            with self.subTest(data=data[:40]):
                result = subprocess.run([sys.executable, "-I", "-B", str(MODE / "fallback.py")], input=data,
                                        capture_output=True, timeout=60)
                self.assertEqual((result.returncode, result.stdout.decode()), expected)
                self.assertEqual(result.stderr.decode().startswith(reason), True, result.stderr.decode())

    def test_the_fallback_reads_the_whole_event_in_pieces(self):
        import io
        fallback = _fallback()
        self.assertEqual(fallback.main(io.BytesIO(self.main)), 0)
        self.assertEqual(fallback.main(io.BytesIO(self.sub)), fallback.SUBAGENT)
        self.assertEqual(fallback.main(io.BytesIO(b"")), fallback.UNREAD, "nothing left to read: the event was consumed")
        self.addCleanup(setattr, fallback, "CHUNK", fallback.CHUNK)
        for chunk in range(1, len(fallback.KEY) + 2):
            fallback.CHUNK = chunk
            with self.subTest(chunk=chunk):
                self.assertEqual(fallback.main(io.BytesIO(b"x" * 7 + self.sub)), 2)
                self.assertEqual(fallback.main(io.BytesIO(self.main)), 0)

        class Broken(io.RawIOBase):
            def read(self, size=-1):
                raise OSError("read failed")

        self.assertEqual(fallback.main(Broken()), fallback.UNREAD)
        # Fourth review: the rest of an event whose start hook.py read is not an event.
        for data in (self.main[10:], self.sub[-40:],
                     b"[1]", b'{"tool_name": "Read"}', b"x" * 100):
            with self.subTest(data=data[:40]):
                self.assertEqual(fallback.main(io.BytesIO(data)), fallback.UNREAD)
        # Fifth review: the parsed event is checked too, so a key written with escapes or
        # an event in UTF-16 is refused like the plain one.
        escaped = self.sub.replace(b'"agent_id"', b'"\\u0061gent_id"')
        self.assertNotIn(fallback.KEY, escaped)
        for data in (escaped, self.sub.decode("utf-8").encode("utf-16")):
            with self.subTest(data=data[:20]):
                self.assertEqual(fallback.main(io.BytesIO(data)), fallback.SUBAGENT)

    def test_a_hook_py_that_read_part_of_the_event_never_lets_a_subagent_through(self):
        # Fourth review: a hook.py from before 8cb2220 read 32 MiB of a larger event and
        # exited 2; the fallback then saw only the rest, without "agent_id", and passed it.
        data = ('{"agent_id": "a", "agent_type": "gaie-specialist", "hook_event_name": "PreToolUse", '
                '"tool_name": "Write", "tool_input": {"file_path": "x.md", "content": "' + "y" * 4000 + '"}}').encode()
        hook_path = self.project / ".claude/f1-automatic/hook.py"
        for size in (16, 64, 1000):
            with self.subTest(size=size):
                hook_path.write_text(f"import sys; sys.stdin.buffer.read({size}); sys.exit(2)\n", encoding="utf-8")
                code, out, err = self.gate(data)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("F1: hook.py read the event and gave no decision", err)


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

    def test_loading_the_engine_on_demand_changes_no_prompt_context(self):
        """Review L4-06: only a prompt with a command word needs engineering_os.automatic."""
        automatic, automatic_hooks, router = hook._engine()

        def reference(event):  # the earlier path: the shared adapter first, for every prompt
            shared = automatic_hooks.context_from_event(event, hub_root=hook.ROOT)
            if shared:
                return shared["hookSpecificOutput"]["additionalContext"]
            if event.get("agent_id") is not None or not hook._in_scope_workspace(event, automatic):
                return None
            picks = hook.shortlist(event["prompt"], hook.build_index(hook.ROOT, router), router)
            return hook.shortlist_context(picks) if picks else None

        prompts = [*ORDINARY, *ENGINEERING, "upgrade Sadeed and fix its errors", "طور سديد وسرّعه",
                   "افحص سديد", "don't upgrade anything", "", " ", "x" * (router.MAX_TEXT + 1)]
        for prompt in prompts:
            for extra in ({}, {"agent_id": "a1"}):
                with self.subTest(prompt=prompt[:40], **extra):
                    event = prompt_event(prompt, **extra)
                    self.assertEqual(hook.prompt_context(event), reference(event))
        self.assertTrue(hook._may_be_command("upgrade Sadeed", router))
        self.assertFalse(hook._may_be_command("What is the capital of France?", router))
        self.assertFalse(hook._may_be_command(None, router))

    def test_a_router_that_fails_leaves_the_prompt_to_the_shared_adapter(self):
        """Review of #86: when the command-word check itself fails, the full engine decides, as before."""
        router = hook._router()

        class Broken:
            MAX_TEXT = router.MAX_TEXT

            @staticmethod
            def policy():
                return router.policy()

            @staticmethod
            def classify(prompt, policy):
                raise RuntimeError("router failed")

        self.assertTrue(hook._may_be_command("What is the capital of France?", Broken))
        self.assertFalse(hook._may_be_command("", Broken))  # nothing to classify: still no context

    def test_a_prompt_without_a_command_word_does_not_load_the_engine(self):
        script = ("import importlib.util, json, sys\n"
                  "spec = importlib.util.spec_from_file_location('h', sys.argv[1])\n"
                  "h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)\n"
                  "event = {'hook_event_name': 'UserPromptSubmit', 'cwd': sys.argv[2], 'prompt': sys.argv[3]}\n"
                  "context = h.prompt_context(event)\n"
                  "print(json.dumps([context is not None, 'engineering_os.automatic' in sys.modules]))\n")
        for prompt, expected in (("What is the capital of France?", [False, False]),
                                 ("Add a security review of the dependency supply chain", [True, False]),
                                 ("upgrade Sadeed and fix its errors", [True, True])):
            with self.subTest(prompt=prompt):
                done = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(ROOT / ".claude/f1-automatic/hook.py"),
                                       str(ROOT), prompt], capture_output=True, text=True, timeout=60, cwd=ROOT)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout), expected)

    def test_each_counted_term_needs_a_prompt_word_of_its_own(self):
        # Third review: «السينمائي» stood behind three units and counted three times; a
        # two-word phrase («الذكاء الاصطناعي») must still count once.
        for origins, expected in (([], 0), ([{0}], 1), ([{0}, {0}, {0}], 1), ([{0, 1}], 1), ([{0, 1}, {0, 1}], 2),
                                  ([{0}, {1}], 2), ([{0, 1}, {0}], 2), ([{0}, {0, 1}, {1}], 2)):
            with self.subTest(origins=origins):
                self.assertEqual(hook._distinct_terms([frozenset(o) for o in origins], 2), expected)
        self.assertEqual(hook._distinct_terms([frozenset({0}), frozenset({0, 1}), frozenset({1, 2})], 3), 3)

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
        self.assertTrue(text.startswith(automatic.STARTUP_CONTEXT))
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

    def test_context7_aliases_and_resource_reads_are_refused_for_every_agent(self):
        """Review L3-04: the other names Context7's tools go by, and MCP resource tools aimed at it."""
        calls = (("mcp__context-7__query-docs", {}), ("mcp__upstash__resolve-library-id", {}),
                 ("mcp__docs__query-docs", {}), ("ListMcpResourcesTool", {"server": "Context7"}),
                 ("ReadMcpResourceTool", {"server": "docs", "uri": "context7://vercel/next.js"}),
                 ("ReadMcpResourceDirTool", {"server": "context-7", "uri": "x://y"}))
        for agent in ("general-purpose", "gaie-verifier", "gaie-specialist"):
            for tool, tool_input in calls:
                with self.subTest(agent=agent, tool=tool):
                    self.assertIn("Context7", self.decide(tool, tool_input, agent))
        self.assertIsNone(self.decide("ListMcpResourcesTool", {"server": "github"}, "general-purpose"))
        for tool, tool_input in calls:
            self.assertIsNone(self.decide(tool, tool_input, None), "the main session keeps the normal flow")

    def test_the_context7_pattern_covers_the_ownership_policy_markers(self):
        policy = json.loads((ROOT / "governance/policies/component-ownership.json").read_text(encoding="utf-8"))
        context7 = policy["components"]["Context7"]
        for marker in (*context7["protected_path_markers"], *context7["shared_change_markers"]):
            with self.subTest(marker=marker):
                self.assertRegex(marker, hook.CONTEXT7)

    def test_gaie_agents_may_not_run_a_call_on_another_machine(self):
        """Review L2-03: `_host` runs a call elsewhere, where neither the grant nor hand-in looks."""
        hook.write_grant("item-1", ["docs"], ["git status --short"], 600, root=self.root)
        self.assertIsNone(self.decide("Write", {"file_path": "docs/a.md"}, "gaie-specialist"))
        for agent, tool, tool_input in (("gaie-specialist", "Write", {"file_path": "docs/a.md"}),
                                        ("gaie-specialist", "Bash", {"command": "git status --short"}),
                                        ("gaie-verifier", "Read", {"file_path": "README.md"})):
            with self.subTest(agent=agent, tool=tool):
                self.assertIn("another machine", self.decide(tool, {**tool_input, "_host": "laptop"}, agent))
        self.assertIsNone(self.decide("Read", {"file_path": "README.md", "_host": "laptop"}, "general-purpose"))
        self.assertIsNone(self.decide("Write", {"file_path": "x", "_host": "laptop"}, None))

    def test_a_served_call_without_an_agent_type_may_only_read(self):
        """Review L2-04: the host drops agent_type for a tool call served for another session."""
        def served(tool, tool_input):
            event = {"hook_event_name": "PreToolUse", "cwd": str(self.root), "tool_name": tool,
                     "tool_input": tool_input, "agent_id": "served-1"}
            return hook.tool_decision(event, root=self.root)
        self.assertIsNone(served("Read", {"file_path": "README.md"}))
        self.assertIsNone(served("Grep", {"pattern": "x"}))
        for tool, tool_input in (("Write", {"file_path": "docs/a.md"}), ("Bash", {"command": "ls"}),
                                 ("Edit", {"file_path": "docs/a.md"}), ("mcp__github__create_issue", {})):
            with self.subTest(tool=tool):
                self.assertIn("no agent type", served(tool, tool_input))

    def test_a_blank_agent_type_counts_as_none(self):
        """Review of #86: "", "  " or "plugin:" names no agent, so it gets no role and may only read."""
        for agent in ("", "  ", "gaie:", "acme: "):
            with self.subTest(agent=agent):
                self.assertIsNone(self.decide("Read", {"file_path": "README.md"}, agent))
                self.assertIn("no agent type", self.decide("Write", {"file_path": "docs/a.md"}, agent))
                self.assertIn("no agent type", self.decide("Bash", {"command": "ls"}, agent))
        # Surrounding spaces do not take a GAIE role out of the gate.
        self.assertIn("no active write grant", self.decide("Write", {"file_path": "docs/a.md"}, " gaie-specialist "))
        self.assertIn("read-only", self.decide("Write", {"file_path": "docs/a.md"}, "gaie:gaie-verifier "))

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
                                 (now + 600, now + 1200), (now + 3000, now + 6600), (now + 61, now + 120),
                                 (now + 50, now + 3650)):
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
        # Revoking by digest removes the grant; a different digest is reported, and the grant goes too.
        self.assertTrue(hook.revoke(self.root, digest))
        self.assertIsNone(hook.load_grant(self.root))
        self.assertTrue(hook.revoke(self.root, digest), "nothing left to revoke")
        hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        self.assertFalse(hook.revoke(self.root, "0" * 64))
        self.assertIsNone(hook.load_grant(self.root), "a grant with another digest is removed as well")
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
        tracked = tuple(rel for rel in hook.GATE_FILES if rel != ".claude/settings.local.json")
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
        for rel in ("README.md",) + hook.GATE_FILES:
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
                result = hook.hand_in(self.root, expect)
                if hide is hide_with_a_clean_filter:
                    # The filter needs the repository config, which hand-in compares; the
                    # tree walk itself never applies the filter either.
                    self.assertEqual((result["status"], result["git_changed"]), ("git-changed", ["config"]))
                    self.assertIn(hidden, hook._changed(self.root, grant["head"]), "seen with the filter active")
                elif hide is hide_with_a_self_ignoring_gitignore:
                    self.assertEqual((result["status"], result["git_changed"]), ("git-changed", [".gitignore"]))
                    self.assertIn(hidden, result["outside"])
                else:
                    self.assertEqual(result["status"], "out-of-scope")
                    self.assertIn(hidden, result["outside"])
                (self.root / ".git/config").write_bytes(config)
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

        for argv in (("grant", "--task", "item-1", "--path", "docs"),
                     ("grant", "--task", "item-1", "--path", "docs", "--no-lease", "--lease", "a" * 32),
                     ("grant", "--task", "item-1", "--path", "docs", "--lease", "a" * 32)):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                cli(*argv)  # the shared protocol binds a grant to its lease; --no-lease says it does not
        self.assertFalse(hook.grant_file(self.root).exists())
        code, out = cli("grant", "--task", "item-1", "--path", "docs", "--command", "git status --short", "--ttl", "600",
                        "--no-lease")
        printed = json.loads(out)
        self.assertEqual((printed["lease"], printed["receipt"]), (None, {"kind": "f1-grant", "sha256": printed["sha256"]}))
        self.assertEqual((code, printed["paths"]), (0, ["docs"]))
        self.assertEqual(printed["sha256"], hashlib.sha256(hook.grant_file(self.root).read_bytes()).hexdigest())
        (self.root / "docs/a.md").write_text("work\n", encoding="utf-8")
        code, out = cli("hand-in", "--expect", printed["sha256"])
        self.assertEqual(code, 0)
        result = json.loads(out)
        receipt = result.pop("receipt")
        self.assertEqual(receipt, {"kind": "f1-hand-in", "sha256": hook._canonical_sha(result)})
        self.assertTrue(hook.grant_file(self.root).exists(), "an in-scope hand-in keeps the grant")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli("hand-in")
        self.assertEqual(caught.exception.code, 2, "hand-in needs --expect; a malformed one ends the grant")
        self.assertTrue(hook.grant_file(self.root).exists())
        code, out = cli("hand-in", "--expect", "0" * 64)
        self.assertEqual((code, json.loads(out)["status"], json.loads(out)["revoked"]), (1, "grant-changed", True))
        self.assertFalse(hook.grant_file(self.root).exists(), "a failed hand-in ends the grant")
        self.assertIn("no active write grant", self.decide("Write", {"file_path": "docs/a.md"}, "gaie-specialist"))
        printed = json.loads(cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600", "--no-lease")[1])
        (self.root / "stray.txt").write_text("x\n", encoding="utf-8")
        code, out = cli("hand-in", "--expect", printed["sha256"])
        self.assertEqual((code, json.loads(out)["outside"], json.loads(out)["revoked"]), (1, ["stray.txt"], True))
        self.assertFalse(hook.grant_file(self.root).exists())
        self.assertEqual(json.loads(cli("hand-in", "--expect", printed["sha256"])[1])["status"], "no-grant")
        printed = json.loads(cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600", "--no-lease")[1])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "7200", "--no-lease")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("grant", "--task", "item-2", "--path", "src", "--ttl", "600", "--no-lease")  # one writer at a time
        self.assertEqual(cli("revoke", "--expect", printed["sha256"]), (0, ""))
        self.assertFalse(hook.grant_file(self.root).exists())
        cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600", "--no-lease")
        # A digest mismatch is reported with exit 1, and the grant is removed all the same.
        code, out = cli("revoke", "--expect", "0" * 64)
        self.assertEqual((code, json.loads(out)), (1, {"status": "grant-changed", "revoked": True}))
        self.assertFalse(hook.grant_file(self.root).exists())
        cli("grant", "--task", "item-1", "--path", "docs", "--ttl", "600", "--no-lease")
        self.assertEqual(cli("revoke"), (0, ""))
        self.assertFalse(hook.grant_file(self.root).exists())

    def assert_denied(self, result, reason=None):
        code, out, _ = result
        self.assertEqual(code, 0, "hook.py refuses with a JSON deny, never by exit code")
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        if reason:
            self.assertIn(reason, decision["permissionDecisionReason"])

    def test_the_gate_process_fails_closed_only_for_subagents(self):
        self.assert_denied(run_hook("tool", None, raw=b'{"agent_id": "a", broken'), "the tool gate failed")
        self.assertEqual(run_hook("tool", None, raw=b'{"tool_name": broken'), ALLOW)
        code, out, _ = run_hook("tool", tool_event("Write", {"file_path": "x"}, "gaie-verifier"))
        self.assertEqual(code, 0)
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertEqual(run_hook("tool", tool_event("Write", {"file_path": "x"})), ALLOW)
        # Valid JSON the gate cannot use: refused when it names a subagent, otherwise left alone.
        self.assert_denied(run_hook("tool", None, raw=b'["agent_id"]'))
        self.assertEqual(run_hook("tool", None, raw=b"[1]"), ALLOW)
        # A subagent with another agent_type keeps the normal flow, even with a malformed tool_input.
        self.assertEqual(run_hook("tool", None, raw=b'{"agent_id": "a", "agent_type": "helper", "tool_name": "Write", '
                                                    b'"tool_input": "x"}'), ALLOW)
        # One with no agent_type at all (a served call) can be given no role, so it may only read.
        self.assert_denied(run_hook("tool", None, raw=b'{"agent_id": "a", "tool_name": "Write", "tool_input": "x"}'),
                           "no agent type")
        self.assertEqual(run_hook("tool", None, raw=b'{"agent_id": "a", "tool_name": "Read", '
                                                    b'"tool_input": {"file_path": "README.md"}}'), ALLOW)
        # An empty event cannot be told apart, so it is refused for every session.
        self.assert_denied(run_hook("tool", None, raw=b""))

    def test_large_subagent_writes_are_still_gated(self):
        big = tool_event("Write", {"file_path": str(ROOT / "outside.md"), "content": "x" * (512 * 1024)}, "gaie-specialist")
        big = {"tool_input": big.pop("tool_input"), **big}  # agent_id after a large field, as the host may send it
        code, out, _ = run_hook("tool", big)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_events_too_large_to_parse_are_refused_only_for_subagents(self):
        content = "x" * (hook.MAX_TOOL_EVENT_BYTES + 3 * 1024 * 1024)
        main = json.dumps(tool_event("Write", {"file_path": "big.bin", "content": content})).encode()
        self.assertEqual(run_hook("tool", None, raw=main), ALLOW, "the main session keeps the normal flow")
        sub = tool_event("Write", {"file_path": "big.bin", "content": content}, "gaie-specialist")
        sub = json.dumps({"tool_input": sub.pop("tool_input"), **sub}).encode()  # agent_id past the size limit
        self.assertGreater(sub.index(b'"agent_id"'), hook.MAX_TOOL_EVENT_BYTES)
        self.assert_denied(run_hook("tool", None, raw=sub), "too large")
        first = {"agent_id": "agent-1", "agent_type": "gaie-specialist"}
        first.update(tool_event("Write", {"file_path": "big.bin", "content": content}, "gaie-specialist"))
        first = json.dumps(first).encode()
        self.assertLess(first.index(b'"agent_id"'), hook.MAX_TOOL_EVENT_BYTES, "agent_id inside the parsed head")
        self.assert_denied(run_hook("tool", None, raw=first), "too large")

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


def _repo(test, branch=None):
    root = pathlib.Path(tempfile.mkdtemp()).resolve()
    test.addCleanup(shutil.rmtree, root)
    git(root, "init", "-q")
    (root / "docs").mkdir()
    (root / "docs/a.md").write_text("a\n", encoding="utf-8")
    (root / "README.md").write_text("r\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    if branch:
        git(root, "checkout", "-q", "-b", branch)
    return root


class GrantSafetyTests(unittest.TestCase):
    """Review findings H1, L3, L6 and L8 on the grant and the hand-in."""

    def setUp(self):
        self.root = _repo(self)

    def grant(self, paths=("docs",)):
        record = hook.write_grant("item-1", list(paths), [], 600, root=self.root)
        return record, hashlib.sha256(hook.grant_bytes(record)).hexdigest()

    def test_no_grant_may_name_a_gate_file_or_the_mode_folder(self):
        for path in (".claude", ".claude/", ".claude/f1-automatic", ".claude/f1-automatic/hook.py",
                     ".claude/f1-automatic/new.py", ".claude/f1-automatic/sub/x", ".claude/settings.json",
                     ".claude/settings.local.json", ".claude/settings.local.json/x", ".Claude/F1-Automatic/hook.py",
                     ".claude/f1-automatic/fallback.py", ".claude/f1-automatic/tool-map.json"):
            with self.subTest(path=path):
                self.assertFalse(hook._valid_path(path))
                with self.assertRaises(ValueError):
                    hook.write_grant("item-1", ["docs", path], [], 600, root=self.root)
        for path in (".claude/agents", ".claude/agents/gaie-specialist.md", ".claude/settings.jsonx", "docs/.claude"):
            with self.subTest(path=path):
                self.assertTrue(hook._valid_path(path))
        # A grant rewritten to hold one is not a grant, for the gate and for hand-in.
        record, _ = self.grant()
        for path in (".claude", ".claude/f1-automatic/hook.py"):
            hook.grant_file(self.root).write_bytes(hook.grant_bytes({**record, "paths": ["docs", path]}))
            with self.subTest(path=path):
                self.assertIsNone(hook.load_grant(self.root))
                self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")
                event = tool_event("Write", {"file_path": ".claude/f1-automatic/hook.py"}, "gaie-specialist",
                                   cwd=self.root)
                self.assertIn("no active write grant", hook.tool_decision(event, root=self.root))

    def test_no_grant_may_name_the_engine_the_hooks_import_or_a_file_that_shadows_it(self):
        # Second review, H1: a specialist who could write this code would run it outside
        # the gate at the next prompt, before any review.
        for name in hook.IMPORTED:
            self.assertTrue((ROOT / name).exists(), name)
        for path in ("engineering_os", "engineering_os/automatic.py", "engineering_os/new.py",
                     "engineering_os/__pycache__", "engineering_os/automatic.cpython-313-x86_64-linux-gnu.so",
                     "engineering_os.py", "Engineering_OS/x.py", "scripts", "scripts/security_scan.py",
                     "scripts/security_scan", "scripts/security_scan/__init__.py", "scripts/security_scan.abi3.so",
                     "scripts/__init__.py", "scripts/__init__.so", "scripts/__pycache__/security_scan.cpython-313.pyc",
                     "scripts.py", "scripts.so", ".GIT", ".Git/hooks", ".GIT/hooks/pre-commit"):
            with self.subTest(path=path):
                self.assertFalse(hook._valid_path(path))
                with self.assertRaises(ValueError):
                    hook.write_grant("item-1", ["docs", path], [], 600, root=self.root)
        for path in ("scripts/probe_tool.py", "docs", "engineering-notes/a.md", "tools/x/check.py"):
            with self.subTest(path=path):
                self.assertTrue(hook._valid_path(path))

    def test_every_checkout_module_the_hooks_import_is_protected_and_after_the_standard_library(self):
        snippet = r"""
import contextlib, io, json, os, runpy, sys
hook_path, root, mode = sys.argv[1:4]
events = {
    "start": {"hook_event_name": "SessionStart", "cwd": root, "session_id": "s", "source": "startup"},
    "prompt": {"hook_event_name": "UserPromptSubmit", "cwd": root, "session_id": "s",
               "prompt": "Add a security review of the dependency supply chain"},
    "tool": {"hook_event_name": "PreToolUse", "cwd": root, "tool_name": "Write",
             "tool_input": {"file_path": "docs/x.md"}, "agent_id": "a", "agent_type": "gaie-specialist"},
}
if mode == "lease":
    import tempfile
    space = runpy.run_path(hook_path, run_name="f1_hook")
    state = tempfile.mkdtemp()
    with open(os.path.join(state, "state.json"), "w") as handle:
        handle.write("{}")
    try:
        space["lease_binding"](state, "item-1", "0" * 32, ["docs"], root=root)
    except ValueError:
        pass  # no such lease; the store's code was imported to find that out
    import engineering_os.orchestration
else:
    sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps(events.get(mode, {})).encode()))
    sys.argv = [hook_path, mode] + (["build an accessible RTL dashboard"] if mode == "shortlist" else [])
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            runpy.run_path(hook_path, run_name="__main__")
        except SystemExit:
            pass
inside = sorted({os.path.relpath(m.__file__, root) for m in list(sys.modules.values())
                 if getattr(m, "__file__", None) and os.path.abspath(m.__file__).startswith(root + os.sep)})
print(json.dumps({"inside": inside, "off_path": root not in sys.path and "" not in sys.path}))
"""
        seen = set()
        for mode in ("start", "prompt", "shortlist", "lease", "tool"):
            with self.subTest(mode=mode):
                result = subprocess.run([sys.executable, "-I", "-B", "-c", snippet, str(HOOK), str(ROOT), mode],
                                        capture_output=True, timeout=120, cwd=ROOT)
                self.assertEqual(result.returncode, 0, result.stderr.decode()[-2000:])
                report = json.loads(result.stdout.decode().strip().splitlines()[-1])
                self.assertTrue(report["off_path"], "the checkout never goes on sys.path")
                if mode == "tool":
                    self.assertEqual(report["inside"], [], "the tool gate loads no checkout code")
                for rel in report["inside"]:
                    seen.add(rel)
                    self.assertTrue(hook._protected(rel), f"{rel} is imported by the hooks but a grant may name it")
        self.assertIn("engineering_os/automatic.py", seen)
        self.assertIn("engineering_os/orchestration.py", seen)

    def test_the_checkout_finder_serves_only_the_hub_packages(self):
        # Third review: with the checkout appended to sys.path, a file at its top level
        # stood in for an optional standard module this interpreter lacks (_uuid, _ctypes).
        # Fourth review: behind the standard finders, another scripts/ folder on sys.path
        # (a site-packages namespace portion) took the place of the checkout's own.
        fake = pathlib.Path(tempfile.mkdtemp()).resolve()
        other = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, fake)
        self.addCleanup(shutil.rmtree, other)
        for base in (fake, other):
            (base / "engineering_os").mkdir()
            (base / "engineering_os/__init__.py").write_text("", encoding="utf-8")
            (base / "scripts").mkdir()  # a namespace package, as in this repository
            (base / "scripts/security_scan.py").write_text("", encoding="utf-8")
        for name in ("zz_f1_probe.py", "_uuid.py", "json.py"):
            (fake / name).write_text("raise SystemExit('checkout module imported')\n", encoding="utf-8")
        snippet = r"""
import importlib.util, json, runpy, sys
sys.path.append(sys.argv[3])
space = runpy.run_path(sys.argv[1], run_name="f1_hook")
space["_import_checkout"](sys.argv[2])
space["_import_checkout"](sys.argv[2])
import engineering_os, scripts.security_scan, json as stdlib_json
report = {"finders": sum(type(f).__name__ == "_CheckoutFinder" for f in sys.meta_path),
          "first": type(sys.meta_path[0]).__name__,
          "hub": [engineering_os.__file__, scripts.security_scan.__file__], "portions": list(scripts.__path__),
          "json": stdlib_json.__file__,
          "zz": importlib.util.find_spec("zz_f1_probe") is not None, "on_path": sys.argv[2] in sys.path}
try:
    import _uuid
    report["uuid"] = _uuid.__file__ if hasattr(_uuid, "__file__") else "builtin"
except ImportError:
    report["uuid"] = None
print(json.dumps(report))
"""
        result = subprocess.run([sys.executable, "-I", "-B", "-c", snippet, str(HOOK), str(fake), str(other)],
                                capture_output=True, timeout=60, cwd=fake)
        self.assertEqual(result.returncode, 0, result.stderr.decode()[-2000:])
        report = json.loads(result.stdout.decode().strip().splitlines()[-1])
        self.assertEqual((report["finders"], report["first"]), (1, "_CheckoutFinder"), "added once, ahead")
        self.assertEqual(report["hub"], [str(fake / "engineering_os/__init__.py"),
                                         str(fake / "scripts/security_scan.py")])
        self.assertEqual(report["portions"], [str(fake / "scripts")], "no other scripts/ portion")
        self.assertFalse(report["json"].startswith(str(fake)))
        self.assertFalse(report["zz"], "no other top-level name is served from the checkout")
        self.assertFalse(report["on_path"])
        self.assertFalse(str(report["uuid"]).startswith(str(fake)))

    def test_a_file_name_that_is_not_utf8_never_breaks_hand_in(self):
        # Third review: the receipt digest failed on such a name, after the try, and the
        # traceback left the grant in place.
        import contextlib
        import io
        record, digest = self.grant()
        with open(os.path.join(bytes(self.root), b"docs/\xff.txt"), "wb") as handle:
            handle.write(b"x")
        self.assertEqual(hook.hand_in(self.root, digest)["status"], "in-scope")
        with open(os.path.join(bytes(self.root), b"\xfe.txt"), "wb") as handle:
            handle.write(b"x")
        result = hook.hand_in(self.root, digest)
        self.assertEqual((result["status"], result["outside"]), ("out-of-scope", ["\udcfe.txt"]))
        self.assertEqual(result["receipt"]["kind"], "f1-hand-in")
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = hook.main(["hand-in", "--expect", digest])
        printed = json.loads(out.getvalue())
        self.assertEqual((code, printed["status"], printed["revoked"]), (1, "out-of-scope", True))
        self.assertFalse(hook.grant_file(self.root).exists())

    def test_an_unusable_lock_file_never_keeps_a_grant_alive(self):
        # Third review: revoke took the lock first, so a grant.lock that is a link, a FIFO
        # or a directory left the grant active after a failed hand-in.
        import contextlib
        import io
        from unittest import mock
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root
        for kind in ("symlink", "fifo", "directory"):
            for how in ("revoke", "hand-in"):
                with self.subTest(kind=kind, how=how):
                    record, digest = self.grant()
                    lock = hook.grant_file(self.root).parent / "grant.lock"
                    lock.unlink()
                    if kind == "symlink":
                        lock.symlink_to(self.root / "README.md")
                    elif kind == "fifo":
                        os.mkfifo(lock)
                    else:
                        lock.mkdir()
                    if how == "revoke":
                        self.assertTrue(hook.revoke(self.root, digest))
                    else:
                        out = io.StringIO()
                        with mock.patch.object(hook, "_changed", side_effect=OSError("disk")), \
                                contextlib.redirect_stdout(out):
                            code = hook.main(["hand-in", "--expect", digest])
                        printed = json.loads(out.getvalue())
                        self.assertEqual((code, printed["status"], printed["revoked"]), (1, "hand-in-error", True))
                    self.assertFalse(hook.grant_file(self.root).exists())
                    (lock.rmdir if kind == "directory" else lock.unlink)()
        # A folder that is itself a link is still refused, lock or not.
        folder = hook.grant_file(self.root).parent
        shutil.rmtree(folder)
        elsewhere = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, elsewhere)
        folder.symlink_to(elsewhere)
        with self.assertRaises(ValueError):
            hook.revoke(self.root)

    def test_a_malformed_digest_still_ends_the_grant(self):
        # Fourth review: a digest in capitals or with a prefix made the CLI exit 2 before
        # it revoked anything, so the grant stayed active.
        import contextlib
        import io
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root
        for action in ("revoke", "hand-in"):
            for make in (str.upper, lambda digest: "sha256:" + digest, lambda digest: digest[:-1]):
                record, digest = self.grant()
                with self.subTest(action=action, expect=make(digest)[:12]):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        code = hook.main([action, "--expect", make(digest)])
                    printed = json.loads(out.getvalue())
                    expected = "malformed-expect" if action == "revoke" else "hand-in-error"
                    self.assertEqual((code, printed["status"], printed["revoked"]), (1, expected, True))
                    self.assertIn("64-character sha256", printed["reason"])
                    self.assertFalse(hook.grant_file(self.root).exists())
                    if action == "hand-in":  # fifth review: every hand-in status prints a receipt
                        receipt = printed.pop("receipt")
                        printed.pop("revoked")
                        self.assertEqual(receipt, {"kind": "f1-hand-in", "sha256": hook._canonical_sha(printed)})

    def test_git_names_are_compared_without_case(self):
        # Second review, L3: a case-insensitive file system aliases .GIT and .GitIgnore.
        self.assertIsNone(hook._relative(".GIT/hooks/pre-commit", self.root, root=self.root))
        self.assertIsNone(hook._relative(".Git", self.root, root=self.root))
        record, digest = self.grant()
        (self.root / "docs/.GitIgnore").write_text("*.md\n", encoding="utf-8")
        result = hook.hand_in(self.root, digest)
        self.assertEqual((result["status"], result["git_changed"]), ("git-changed", [".gitignore"]))

    def test_a_hand_in_that_cannot_finish_fails_and_ends_the_grant(self):
        # Second review, M4: a listing that times out or a Git error used to escape as a
        # traceback and leave the grant in place.
        import contextlib
        import io
        from unittest import mock
        record, digest = self.grant()
        for error in (subprocess.TimeoutExpired(["git"], 30), subprocess.CalledProcessError(128, ["git"]),
                      OSError("disk")):
            with self.subTest(error=type(error).__name__), mock.patch.object(hook, "_changed", side_effect=error):
                result = hook.hand_in(self.root, digest)
                self.assertEqual((result["status"], result["error"]), ("hand-in-error", type(error).__name__))
                self.assertEqual(result["receipt"]["kind"], "f1-hand-in")
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root
        out = io.StringIO()
        with mock.patch.object(hook, "_changed", side_effect=subprocess.TimeoutExpired(["git"], 30)), \
                contextlib.redirect_stdout(out):
            code = hook.main(["hand-in", "--expect", digest])
        printed = json.loads(out.getvalue())
        self.assertEqual((code, printed["status"], printed["revoked"]), (1, "hand-in-error", True))
        self.assertFalse(hook.grant_file(self.root).exists())

    def test_a_grant_that_cannot_take_the_lock_fails_without_a_traceback(self):
        # Second review, L8.
        import contextlib
        import io
        folder = hook.grant_file(self.root).parent
        folder.mkdir(mode=0o700)
        (folder / "grant.lock").symlink_to(self.root / "README.md")
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            hook.main(["grant", "--task", "item-1", "--path", "docs", "--no-lease"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("grant failed", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertFalse(hook.grant_file(self.root).exists())

    def test_the_grant_folder_and_file_must_be_plain(self):
        folder = hook.grant_file(self.root).parent
        elsewhere = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, elsewhere)
        record, _ = self.grant()
        data = hook.grant_file(self.root).read_bytes()
        shutil.rmtree(folder)
        # A linked grant folder is never followed: not to write, read or remove a grant.
        folder.symlink_to(elsewhere, target_is_directory=True)
        (elsewhere / hook.GRANT_NAME).write_bytes(data)
        with self.assertRaisesRegex(ValueError, "not a plain directory"):
            hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        self.assertIsNone(hook.load_grant(self.root))
        self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")
        with self.assertRaisesRegex(ValueError, "not a plain directory"):
            hook.revoke(self.root)
        self.assertTrue((elsewhere / hook.GRANT_NAME).exists())
        folder.unlink()
        # A directory or a FIFO at the grant path is refused, and revoke survives both.
        target = hook.grant_file(self.root)
        folder.mkdir()
        target.mkdir()
        with self.assertRaisesRegex(ValueError, "not a regular file"):
            hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        self.assertTrue(hook.revoke(self.root))
        self.assertFalse(target.exists(), "an empty directory there is removed")
        target.mkdir()
        (target / "keep").write_text("x\n", encoding="utf-8")
        self.assertFalse(hook.revoke(self.root, "0" * 64), "not the expected grant, and no crash")
        self.assertTrue(target.is_dir(), "a directory that is not empty stays; the gate never reads it")
        self.assertIsNone(hook.load_grant(self.root))
        shutil.rmtree(target)
        os.mkfifo(target)
        with self.assertRaisesRegex(ValueError, "not a regular file"):
            hook.write_grant("item-1", ["docs"], [], 600, root=self.root)
        self.assertTrue(hook.revoke(self.root))
        self.assertFalse(os.path.lexists(target))
        self.assertEqual(hook.write_grant("item-1", ["docs"], [], 600, root=self.root)["paths"], record["paths"])

    def test_write_grant_holds_the_lock_across_the_check_and_the_rename(self):
        import fcntl
        import threading
        folder = hook.grant_file(self.root).parent
        folder.mkdir(mode=0o700)
        fd = os.open(folder / "grant.lock", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        done = []
        worker = threading.Thread(target=lambda: done.append(hook.write_grant("item-1", ["docs"], [], 600,
                                                                               root=self.root)))
        worker.start()
        worker.join(0.5)
        self.assertEqual(done, [], "grant waits for the lock")
        self.assertFalse(hook.grant_file(self.root).exists())
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
        worker.join(60)
        self.assertEqual(len(done), 1)
        hook.revoke(self.root)
        results = []

        def race(task):
            try:
                hook.write_grant(task, ["docs"], [], 600, root=self.root)
                results.append(task)
            except ValueError:
                results.append(None)

        threads = [threading.Thread(target=race, args=(f"item-{n}",)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        winners = [task for task in results if task]
        self.assertEqual((len(results), len(winners)), (4, 1), "exactly one of four racing grants is written")
        self.assertEqual(hook.load_grant(self.root)["task"], winners[0])
        self.assertEqual([p.name for p in folder.iterdir() if p.name.endswith(".tmp")], [], "no temporary file is left")

    def test_a_tracked_file_of_another_size_is_changed_without_being_read(self):
        import io
        from unittest import mock
        head = git(self.root, "rev-parse", "HEAD").stdout.decode().strip()
        tree = hook._tree(self.root, head)[0]
        self.assertEqual(tree["README.md"][2], 2, "ls-tree -l gives the size")
        (self.root / "README.md").write_text("longer\n", encoding="utf-8")
        original = hook._open_regular

        def refuse(path, follow=True):
            if str(path).endswith("README.md"):
                raise AssertionError("read a file whose size differs from the commit's")
            return original(path, follow)

        with mock.patch.object(hook, "_open_regular", refuse):
            self.assertIn("README.md", hook._changed(self.root, head))
        (self.root / "README.md").write_text("r\n", encoding="utf-8")
        self.assertEqual(hook._blob(self.root / "README.md", "100644", "sha1", 2), tree["README.md"][1])
        # A file that grows while it is read is changed; the read stops past the size.
        with mock.patch.object(hook, "_open_regular", lambda path, follow=True: io.BytesIO(b"r\n" + b"x" * 4096)):
            self.assertIsNone(hook._blob(self.root / "README.md", "100644", "sha1", 2))

    def test_a_mode_only_change_of_a_file_dirty_before_the_grant_is_out_of_scope(self):
        # Codex review of 508d519: the baseline compared bytes only, so flipping just the
        # executable bit of an out-of-scope file that was already untracked or dirty passed.
        for start_mode, flipped in ((0o644, 0o755), (0o755, 0o644)):
            with self.subTest(start=oct(start_mode)):
                script = self.root / "tool.sh"  # untracked, outside the grant, there before it
                script.write_text("#!/bin/sh\n", encoding="utf-8")
                script.chmod(start_mode)
                record, expect = self.grant()
                self.assertEqual(record["baseline"]["tool.sh"].endswith("+x"), start_mode == 0o755)
                self.assertEqual(hook.hand_in(self.root, expect)["status"], "in-scope")
                script.chmod(flipped)
                result = hook.hand_in(self.root, expect)
                self.assertEqual(result["status"], "out-of-scope")
                self.assertEqual(result["outside"], ["tool.sh"])
                script.chmod(start_mode)
                self.assertEqual(hook.hand_in(self.root, expect)["status"], "in-scope")
                hook.revoke(self.root)
                script.unlink()

    def test_retargeting_a_link_to_a_directory_dirty_before_the_grant_is_out_of_scope(self):
        # Codex review of 4f978d5: a link to a directory cannot be opened as a regular file, and
        # the digest then dropped the link's target, so every such link compared equal.
        for name in ("one", "two"):
            (self.root / "docs" / name).mkdir(parents=True, exist_ok=True)
        link = self.root / "shortcut"  # untracked, outside the grant, there before it
        os.symlink("docs/one", link)
        record, expect = self.grant()
        self.assertTrue(record["baseline"]["shortcut"].startswith("not-a-regular-file:"))
        self.assertEqual(hook.hand_in(self.root, expect)["status"], "in-scope")
        link.unlink()
        os.symlink("docs/two", link)
        result = hook.hand_in(self.root, expect)
        self.assertEqual(result["status"], "out-of-scope")
        self.assertEqual(result["outside"], ["shortcut"])
        link.unlink()
        os.symlink("docs/one", link)
        self.assertEqual(hook.hand_in(self.root, expect)["status"], "in-scope")
        hook.revoke(self.root)
        link.unlink()

    def test_files_past_the_digest_limit_always_count_as_changed(self):
        self.addCleanup(setattr, hook, "MAX_DIGEST_BYTES", hook.MAX_DIGEST_BYTES)
        hook.MAX_DIGEST_BYTES = 4096
        (self.root / "big.bin").write_bytes(b"x" * 8192)  # untracked, outside the grant, there before it
        local = self.root / ".claude/settings.local.json"
        local.parent.mkdir()
        local.write_bytes(b"y" * 8192)
        self.assertEqual(hook._digest(self.root, "big.bin"), hook.TOO_LARGE)
        self.assertFalse(hook._same(hook.TOO_LARGE, hook.TOO_LARGE))
        record, expect = self.grant()
        self.assertEqual(record["baseline"]["big.bin"], hook.TOO_LARGE)
        result = hook.hand_in(self.root, expect)
        self.assertEqual(result["status"], "gate-changed")
        self.assertIn("big.bin", result["outside"])
        self.assertEqual(result["gate_changed"], [".claude/settings.local.json"])
        hook.MAX_DIGEST_BYTES = 8  # the repository config alone is now too large to compare
        result = hook.hand_in(self.root, expect)
        self.assertEqual((result["status"], result["git_changed"]), ("git-changed", ["config"]))

    def test_a_changed_or_new_gitignore_fails_hand_in(self):
        (self.root / ".gitignore").write_text("*.log\n", encoding="utf-8")
        git(self.root, "add", ".gitignore")
        git(self.root, "commit", "-q", "-m", "ignore logs")
        changes = {
            "modified": lambda: (self.root / ".gitignore").write_text("*.log\nstray.txt\n", encoding="utf-8"),
            "deleted": lambda: (self.root / ".gitignore").unlink(),
            "new inside the grant": lambda: (self.root / "docs/.gitignore").write_text("x\n", encoding="utf-8"),
            "new and self-ignoring": lambda: (self.root / "lib").mkdir() or
            (self.root / "lib/.gitignore").write_text("*\n", encoding="utf-8"),
        }
        for name, change in changes.items():
            with self.subTest(change=name):
                hook.revoke(self.root)
                _, expect = self.grant()
                change()
                result = hook.hand_in(self.root, expect)
                self.assertEqual((result["status"], result["git_changed"]), ("git-changed", [".gitignore"]))
                git(self.root, "checkout", "-q", "--", ".")
                git(self.root, "clean", "-qfdx")


class ToolMapTests(unittest.TestCase):
    """One scope policy for Claude Code and Codex tool names (tool-map.json)."""

    def setUp(self):
        self.root = _repo(self)
        self.map = hook.load_tool_map()

    def decide(self, tool, tool_input, agent):
        return hook.tool_decision(tool_event(tool, tool_input, agent, cwd=self.root), root=self.root)

    def test_the_map_covers_the_tools_and_names_both_engines_give_the_gaie_agents(self):
        import re
        for name in ("gaie-specialist", "gaie-verifier"):
            text = (ROOT / ".claude/agents" / f"{name}.md").read_text(encoding="utf-8")
            for tool in re.search(r"^tools: (.+)$", text, re.MULTILINE).group(1).split(", "):
                with self.subTest(agent=name, tool=tool):
                    self.assertIn(tool, self.map["tools"])
                    self.assertIn("claude-code", self.map["tools"][tool]["engines"])
        roles = {"gaie-specialist": "specialist", "gaie-verifier": "verifier"}
        for path in sorted((ROOT / ".codex/agents").glob("gaie-*.toml")):
            name = re.search(r'^name = "([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE).group(1)
            with self.subTest(codex=name):
                self.assertEqual(self.map["roles"][name], roles[path.stem])
        for tool in ("Bash", "apply_patch"):
            self.assertIn("codex", self.map["tools"][tool]["engines"])
        self.assertEqual(self.map["roles"], {**roles, "gaie_specialist": "specialist", "gaie_verifier": "verifier"})

    def test_codex_tool_names_get_the_same_scope_policy(self):
        hook.write_grant("item-1", ["docs", "src"], ["git status --short"], 600, root=self.root)

        def patch(*headers):
            return "*** Begin Patch\n" + "".join(f"*** {header}\n+x\n" for header in headers) + "*** End Patch\n"

        for agent in ("gaie_specialist", "codex:gaie_specialist", "gaie-specialist"):
            allowed = (patch("Add File: docs/new.md"), patch("Update File: docs/a.md", "Delete File: src/x.py"),
                       patch("Update File: docs/a.md\n*** Move to: src/a.md"), patch(f"Add File: {self.root}/docs/b.md"))
            for text in allowed:
                with self.subTest(agent=agent, patch=text):
                    self.assertIsNone(self.decide("apply_patch", {"command": text}, agent))
            refused = (patch("Add File: README.md"), patch("Update File: docs/a.md\n*** Move to: README.md"),
                       patch("Update File: docs/a.md", "Delete File: README.md"), patch("Add File: ../escape.md"),
                       patch(f"Add File: {self.root}/README.md"), patch("Add File: .git/hooks/pre-commit"),
                       patch("Add File: .claude/f1-automatic/hook.py"), patch("Add File: "),
                       "*** Begin Patch\n*** End Patch\n", "", None)
            for text in refused:
                with self.subTest(agent=agent, patch=text):
                    self.assertIn("outside the paths", self.decide("apply_patch", {"command": text}, agent))
            self.assertIsNone(self.decide("Bash", {"command": "git status --short"}, agent))
            self.assertIn("runs only a command", self.decide("Bash", {"command": "git status"}, agent))
            for tool in ("spawn_agent", "update_plan", "web_search", "view_image"):
                self.assertIn("may not use", self.decide(tool, {}, agent))
        for agent in ("gaie_verifier", "codex:gaie_verifier"):
            for tool in ("apply_patch", "Bash", "spawn_agent"):
                with self.subTest(agent=agent, tool=tool):
                    self.assertIn("read-only", self.decide(tool, {"command": "git status --short"}, agent))
        for agent in ("gaie_specialist", "gaie_verifier", "worker"):
            self.assertIn("Context7", self.decide("mcp__context7__query-docs", {}, agent))
        self.assertIsNone(hook.tool_decision(tool_event("apply_patch", {"command": patch("Add File: README.md")},
                                                        cwd=self.root), root=self.root), "the main session")
        hook.revoke(self.root)
        self.assertIn("no active write grant", self.decide("apply_patch", {"command": patch("Add File: docs/x")},
                                                           "gaie_specialist"))

    def test_a_malformed_map_is_never_used(self):
        good = json.loads((MODE / "tool-map.json").read_text(encoding="utf-8"))
        tools = good["tools"]
        variants = ([], {}, {**good, "schema": "other"}, {**good, "roles": {"gaie-specialist": "admin"}},
                    {**good, "roles": {}}, {**good, "refused_for_every_subagent": ""},
                    {**good, "tools": {**tools, "Write": {"class": "write", "engines": ["claude-code"]}}},
                    {**good, "tools": {**tools, "mcp__context7__docs": {"class": "read", "engines": ["codex"]}}},
                    {**good, "tools": {**tools, "Read": {"class": "admin", "engines": ["codex"]}}},
                    {**good, "tools": {**tools, "Read": {"class": "read", "engines": ["other"]}}},
                    {**good, "tools": {**tools, "Read": {"class": "read", "engines": []}}})
        for number, value in enumerate(variants):
            path = self.root / f"map-{number}.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            with self.subTest(number=number), self.assertRaises(ValueError):
                hook.load_tool_map(path)
        large = self.root / "large.json"
        large.write_bytes(b" " * (hook.MAX_TOOL_MAP_BYTES + 1))
        link = self.root / "link.json"
        link.symlink_to(MODE / "tool-map.json")
        for path in (large, link, self.root / "missing.json"):
            with self.subTest(path=path.name), self.assertRaises((OSError, ValueError)):
                hook.load_tool_map(path)
        from unittest import mock
        with mock.patch.object(hook, "load_tool_map", side_effect=ValueError("malformed tool map")):
            for agent in ("general-purpose", "gaie-verifier", "gaie_specialist"):
                with self.subTest(agent=agent):
                    self.assertIn("tool map", self.decide("Read", {"file_path": "README.md"}, agent))
            self.assertIsNone(hook.tool_decision(tool_event("Write", {"file_path": "x"}, cwd=self.root),
                                                 root=self.root), "the main session never reads the map")


class LeaseBindingTests(unittest.TestCase):
    """One grant, hand-in, revoke and review protocol, bound to engineering_os.orchestration leases."""

    def setUp(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from engineering_os import orchestration
        self.root = _repo(self, branch="claude/item-test")
        self.state = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.state)
        self.store = orchestration.TaskStore(self.state)
        lead = {"id": "lead", "engine": "claude-code", "role": "orchestrator"}
        self.worker = {"id": "codex-dev", "engine": "codex", "role": "development"}
        self.store.create_task({"id": "item-1", "project": "hub", "branch": "claude/item-test",
                                "paths": ["docs", "src"], "title": "lease test", "priority": 1}, lead, 0)
        task = self.store.claim("item-1", self.worker, 1, ttl=900)
        self.lease, self.expires = task["lease"]["id"], task["lease"]["expires_at"]

    def bind(self, paths=("docs",), task="item-1", lease=None, **extra):
        return hook.lease_binding(self.state, task, lease or self.lease, list(paths), root=self.root, **extra)

    def test_a_grant_is_bound_to_the_active_lease_and_its_receipts_go_to_submit(self):
        lease = self.bind(["docs/a.md"])
        self.assertEqual((lease["engine"], lease["actor"], lease["expires_at"], lease["branch"]),
                         ("codex", "codex-dev", self.expires, "claude/item-test"))
        grant = hook.write_grant("item-1", ["docs/a.md"], [], 3600, root=self.root, lease=lease)
        self.assertLessEqual(grant["expires_at"], self.expires, "the grant ends with the lease")
        self.assertEqual(hook.load_grant(self.root)["lease"], lease)
        expect = hashlib.sha256(hook.grant_bytes(grant)).hexdigest()
        (self.root / "docs/a.md").write_text("work\n", encoding="utf-8")
        result = hook.hand_in(self.root, expect)
        self.assertEqual((result["status"], result["lease"]["lease_id"]), ("in-scope", self.lease))
        self.assertTrue(hook.revoke(self.root, expect))
        task = self.store.submit("item-1", self.worker, 2, self.lease,
                                 [{"kind": "f1-grant", "sha256": expect}, result["receipt"]])
        self.assertEqual((task["status"], task["receipts"][1]), ("review", result["receipt"]))

    def test_a_lease_that_does_not_cover_the_grant_is_refused(self):
        for change, message in ((dict(lease="0" * 32), "no active lease"), (dict(task="item-2"), "no active lease"),
                                (dict(paths=["README.md"]), "outside the leased task's paths"),
                                (dict(paths=["docsx"]), "outside the leased task's paths"),
                                (dict(lease="xyz"), "32-character"),
                                (dict(now=self.expires - 30), "renew it first")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                self.bind(**change)
        git(self.root, "checkout", "-q", "-b", "claude/other")
        with self.assertRaisesRegex(ValueError, "the lease is for claude/item-test"):
            self.bind()
        git(self.root, "checkout", "-q", "--detach")
        with self.assertRaisesRegex(ValueError, "detached HEAD"):
            self.bind()
        git(self.root, "checkout", "-q", "claude/item-test")
        with self.assertRaisesRegex(ValueError, "no orchestration store"):
            hook.lease_binding(self.root / "docs", "item-1", self.lease, ["docs"], root=self.root)
        lease = self.bind()
        with self.assertRaisesRegex(ValueError, "another task"):
            hook.write_grant("item-2", ["docs"], [], 600, root=self.root, lease=lease)
        with self.assertRaisesRegex(ValueError, "within a minute"):
            hook.write_grant("item-1", ["docs"], [], 600, root=self.root, lease=lease, now=self.expires - 30)

    def test_a_rewritten_lease_record_invalidates_the_grant(self):
        lease = self.bind()
        grant = hook.write_grant("item-1", ["docs"], [], 600, root=self.root, lease=lease)
        for change in ({"lease_id": "z" * 32}, {"engine": "other"}, {"task_version": True}, {"extra": 1},
                       {"expires_at": grant["expires_at"] - 1}, {"task": "Bad Id"}):
            record = {**grant, "lease": {**lease, **change}}
            hook.grant_file(self.root).write_bytes(hook.grant_bytes(record))
            with self.subTest(change=change):
                self.assertIsNone(hook.load_grant(self.root))
        hook.grant_file(self.root).write_bytes(hook.grant_bytes({**grant, "lease": {**lease, "engine": "other"}}))
        self.assertEqual(hook.hand_in(self.root)["status"], "invalid-grant")

    def test_the_cli_grants_under_a_lease(self):
        import contextlib
        import io
        self.addCleanup(setattr, hook, "ROOT", hook.ROOT)
        hook.ROOT = self.root
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = hook.main(["grant", "--task", "item-1", "--path", "docs", "--state-dir", str(self.state),
                              "--lease", self.lease])
        printed = json.loads(out.getvalue())
        self.assertEqual((code, printed["lease"]["lease_id"], printed["lease"]["engine"]), (0, self.lease, "codex"))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            hook.main(["grant", "--task", "item-1", "--path", "README.md", "--state-dir", str(self.state),
                       "--lease", self.lease])


class ProbeTests(unittest.TestCase):
    def test_uncommitted_sources_are_listed_from_nul_separated_status(self):
        spec = importlib.util.spec_from_file_location("f1_probe_z", ROOT / "scripts/probe_f1_claude_host.py")
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        root = _repo(self)
        names = ("a b.txt", 'q"uote.txt', "tab\tname.txt", "plain.txt")
        for name in names:
            (root / name).write_text("x\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "names")
        self.assertEqual(probe._uncommitted(root, list(names) + ["README.md"]), [])
        (root / "a b.txt").write_text("changed\n", encoding="utf-8")
        (root / 'q"uote.txt').unlink()
        git(root, "mv", "plain.txt", "new name.txt")
        (root / "new\nline.txt").write_text("x\n", encoding="utf-8")
        listed = probe._uncommitted(root, list(names) + ["new name.txt", "new\nline.txt", "README.md"])
        self.assertEqual(listed, sorted(["a b.txt", 'q"uote.txt', "new name.txt", "plain.txt", "new\nline.txt"]))


    def test_the_probe_clone_is_the_recorded_base_with_the_bytes_read_before_the_run(self):
        """Review of #86: a commit made while the probe runs must not be what the clone runs."""
        spec = importlib.util.spec_from_file_location("f1_probe_c", ROOT / "scripts/probe_f1_claude_host.py")
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        root = _repo(self)
        base = probe._head(root)
        (root / "later.txt").write_text("x\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "made during the run")
        probe.ROOT = root
        with tempfile.TemporaryDirectory() as work:
            repo = probe._clone(pathlib.Path(work), base, {"hook.py": b"read before the run\n"})
            self.assertEqual(subprocess.run(["git", "-C", str(repo), "symbolic-ref", "--short", "HEAD"], check=True,
                                            capture_output=True, text=True).stdout.strip(), "claude/f1-host-probe")
            self.assertEqual(probe._head(repo), base)
            self.assertFalse((repo / "later.txt").exists())
            self.assertEqual((repo / probe.MODE / "hook.py").read_bytes(), b"read before the run\n")

    def _probe(self, name):
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts/probe_f1_claude_host.py")
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        return probe

    def test_a_hidden_edit_is_found_and_no_filter_program_runs(self):
        """Review of #86: `assume-unchanged` must not hide an edit, and the checkout's clean filter must not run."""
        probe = self._probe("f1_probe_h")
        root = _repo(self)
        marker = root.parent / f"{root.name}-filter-ran"
        self.addCleanup(lambda: marker.unlink(missing_ok=True))
        git(root, "config", "filter.mark.clean", f"sh -c 'touch {marker}; cat'")
        (root / ".git/info/attributes").write_text("* filter=mark\n", encoding="utf-8")
        git(root, "update-index", "--assume-unchanged", "README.md")
        (root / "README.md").write_text("edited\n", encoding="utf-8")
        marker.unlink(missing_ok=True)
        self.assertEqual(probe._uncommitted(root, ["README.md", "docs/a.md"]), ["README.md"])
        self.assertFalse(marker.exists(), "a clean filter ran while the sources were checked")

    def test_no_record_is_written_when_a_source_changes_during_the_run(self):
        """Review of #86: the post-run guard; the measurements read the checkout in place."""
        probe = self._probe("f1_probe_g")
        root = _repo(self)
        for path in probe.SOURCES:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(f"{path}\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "sources")
        probe.ROOT = root
        probe.probe = lambda claude, base, mode: ("2.1.337", {})
        for edit, expected in ((False, 0), (True, 1)):
            def measure():
                if edit:
                    (root / probe.SHARED[0]).write_text("changed during the run\n", encoding="utf-8")
                return {}
            probe.measure = measure
            out = root.parent / f"{root.name}-record.json"
            self.addCleanup(lambda path=out: path.unlink(missing_ok=True))
            with self.subTest(edit=edit), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe.main(["--claude", "claude", "--out", str(out)]), expected)
                self.assertEqual(out.exists(), not edit)
                if not edit:
                    self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["uncommitted_sources"], [])
                    out.unlink()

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
        self.assertEqual(self.record["enforced_sources"], list(module.ENFORCED))
        for path in module.ENFORCED:
            with self.subTest(path=path):
                self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), self.record["sources"][path],
                                 "re-run scripts/probe_f1_claude_host.py after changing this file")
        # Shared inputs are recorded, not enforced: another lane may change them without a probe run.
        # A shared file may be newer than the record; it must still be named, with a digest of what ran.
        self.assertFalse(set(module.SHARED) & set(module.ENFORCED))
        for path in module.SHARED:
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file())
                self.assertRegex(self.record["sources"][path], r"^[0-9a-f]{64}$")

    def test_only_claude_lane_files_are_enforced(self):
        """Cross-lane review L1-02: pinning shared files made every Codex or Dot change fail `test`."""
        probe = importlib.util.spec_from_file_location("f1_probe", ROOT / "scripts/probe_f1_claude_host.py")
        module = importlib.util.module_from_spec(probe)
        probe.loader.exec_module(module)
        for path in module.ENFORCED:
            with self.subTest(path=path):
                self.assertTrue(path.startswith(".claude/f1-automatic/") or path == "scripts/probe_f1_claude_host.py")
        self.assertFalse(set(module.ENFORCED) & set(module.SHARED))
        for path in ("governance/policies/skill-fabric.json", "engineering_os/automatic.py",
                     "engineering_os/gaie_router.py", "engineering_os/orchestration.py"):
            self.assertIn(path, module.SHARED)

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
        self.assertEqual(scenarios["specialist-with-grant"]["revoke_exit"], 0)
        self.assertEqual(scenarios["specialist-with-grant"]["lease"],
                         {"bound": True, "engine": "claude-code", "grant_ends_by_lease": True})
        self.assertEqual(scenarios["specialist-with-grant"]["receipts"], ["f1-grant", "f1-hand-in"])
        self.assertEqual(scenarios["main-session-write"]["files_written"], ["main-session.md"])
        # hook.py broken mid-edit: the host still runs the main session, and fallback.py
        # refuses every call of the subagent.
        # The same with hook.py cut short at a line boundary: it loads and decides nothing.
        for variant in ("broken", "cut"):
            with self.subTest(variant=variant):
                self.assertEqual(results(f"{variant}-hook-main-session"), [("Write", "main-session.md", "allowed")])
                self.assertEqual(scenarios[f"{variant}-hook-main-session"]["files_written"], ["main-session.md"])
                self.assertEqual([result for _, _, result in results(f"{variant}-hook-specialist")], ["refused"] * 5)
                self.assertEqual(scenarios[f"{variant}-hook-specialist"]["files_written"], [])
                self.assertTrue(all("hook.py failed to load" in call["reason"]
                                    for call in scenarios[f"{variant}-hook-specialist"]["calls"]))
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
