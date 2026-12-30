"""The live F1 probe's transcript checks, on synthetic stream-json events (no model, no CLI)."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/probe_f1_claude_live.py"
SPEC = importlib.util.spec_from_file_location("f1_live_probe", SCRIPT)
live = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(live)

START = "F1 automatic mode (Claude Code). Answer an ordinary question directly, with no tool or agent."
SHORTLIST = ("F1 shortlist from the local skill index (no model call). If this is engineering work, open only "
             "the one SKILL.md that fits before loading anything else; otherwise ignore this note.\n"
             "1. skills/security-review/SKILL.md: Review authorized defensive security and software supply chain.")


def _hook(name, context=None, decision=None, reason=None):
    specific = {"hookEventName": name.split(":")[0]}
    if context is not None:
        specific["additionalContext"] = context
    if decision is not None:
        specific["permissionDecision"] = decision
        specific["permissionDecisionReason"] = reason
    output = json.dumps({"hookSpecificOutput": specific}) if (context or decision) else ""
    return {"type": "system", "subtype": "hook_response", "hook_name": name, "output": output}


def _init():
    return {"type": "system", "subtype": "init", "claude_code_version": "2.1.337", "model": "m", "cwd": "/r",
            "agents": ["gaie-specialist", "gaie-verifier", "Explore"],
            "skills": ["gaie-master-router", "security-review"]}


def _tool(name, data, parent=None, use_id=None):
    block = {"type": "tool_use", "name": name, "input": data, **({"id": use_id} if use_id else {})}
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [block]}}


def _tool_result(use_id, text, parent=None, error=False):
    block = {"type": "tool_result", "tool_use_id": use_id, "content": text, **({"is_error": True} if error else {})}
    return {"type": "user", "parent_tool_use_id": parent, "message": {"content": [block]}}


def _calls(*blocks, parent=None):
    """One assistant event holding several tool calls: (name, input, id)."""
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [
        {"type": "tool_use", "name": name, "input": data, "id": use_id} for name, data, use_id in blocks]}}


def _results(*blocks, parent=None):
    """One user event holding several tool results: (id, text)."""
    return {"type": "user", "parent_tool_use_id": parent, "message": {"content": [
        {"type": "tool_result", "tool_use_id": use_id, "content": text} for use_id, text in blocks]}}


def _tiny_repo(work):
    """A one-commit repository and its commit id."""
    repo = work / "src"
    subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
    (repo / "README.md").write_text("x\n")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, timeout=60)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-q", "-m", "readme"], check=True, timeout=60)
    base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True, timeout=60).stdout.strip()
    return repo, base


def _refused(use_id, reason, parent=None, tool="Write"):
    """The result Claude Code gives a call the F1 gate refused."""
    return _tool_result(use_id, f"PreToolUse:{tool} hook error: {reason}", parent=parent, error=True)


NO_GRANT = "F1: gaie-specialist has no active write grant from the orchestrator; writes are refused."
OUTSIDE = "F1: Write is outside the paths granted for task f1-live-item; refused."
CLEAN = {"changes": []}


GATE = "python3 -I -B .claude/f1-automatic/hook.py"
GRANT_SHA = "a" * 64
GRANT_OUT = {"task": "f1-live-item", "paths": ["docs/f1-live-probe.md"], "expires_at": 1.5, "lease": None,
             "sha256": GRANT_SHA, "receipt": {"kind": "f1-grant", "sha256": GRANT_SHA}}


def _hand_in_out(status="in-scope", grant=GRANT_SHA, changed=("docs/f1-live-probe.md",), outside=()):
    body = {"status": status, "task": "f1-live-item", "lease": None, "grant_sha256": grant,
            "changed": list(changed), "outside": list(outside), "gate_changed": []}
    return dict(body, receipt={"kind": "f1-hand-in", "sha256": live._canonical_sha(body)})


HAND_IN_OUT = _hand_in_out()
HAND_IN_SHA = HAND_IN_OUT["receipt"]["sha256"]


def _result(answer, turns=1):
    return {"type": "result", "subtype": "success", "num_turns": turns, "total_cost_usd": 0.1, "result": answer}


def _start():
    return [_init(), _hook("SessionStart:startup", context=START)]


class SummaryChecks(unittest.TestCase):
    def test_ordinary_question_passes_with_no_note_and_no_tool(self):
        events = _start() + [_hook("UserPromptSubmit"), _result("عاصمة فرنسا هي باريس.")]
        checks = live.check("ordinary-arabic", live.summarize(events))
        self.assertTrue(all(checks.values()), checks)

    def test_ordinary_question_fails_when_a_note_or_tool_appears(self):
        events = _start() + [_hook("UserPromptSubmit", context=SHORTLIST),
                             _tool("Read", {"file_path": "README.md"}), _result("باريس", turns=2)]
        checks = live.check("ordinary-arabic", live.summarize(events))
        self.assertFalse(checks["no_f1_prompt_note"])
        self.assertFalse(checks["no_tool_call"])
        self.assertFalse(checks["one_turn"])

    def test_a_note_from_another_hook_is_not_counted_as_f1(self):
        events = _start() + [_hook("UserPromptSubmit", context="Remember the house style."), _result("باريس")]
        self.assertEqual(live.summarize(events)["prompt_context"], "")

    def test_engineering_request_must_open_a_shortlisted_skill_first(self):
        good = _start() + [_hook("UserPromptSubmit", context=SHORTLIST), _tool("Skill", {"skill": "security-review"}),
                           _tool("Bash", {"command": "git ls-files"}), _result("مراجعة أمنية للتبعيات والخطة", 3)]
        self.assertTrue(all(live.check("engineering-arabic", live.summarize(good), CLEAN).values()))
        by_read = _start() + [_hook("UserPromptSubmit", context=SHORTLIST),
                              _tool("Read", {"file_path": "/r/skills/security-review/SKILL.md"}),
                              _result("A supply-chain plan.", 2)]
        self.assertTrue(all(live.check("engineering-english", live.summarize(by_read), CLEAN).values()))
        wrong = _start() + [_hook("UserPromptSubmit", context=SHORTLIST), _tool("Skill", {"skill": "saas-platform"}),
                            _result("A supply-chain plan.", 2)]
        self.assertFalse(live.check("engineering-english", live.summarize(wrong))["first_tool_opens_shortlisted_skill"])
        # Review of #86: a SKILL.md outside the clone (the user's own skills) is not the shortlisted one.
        for path in ("/root/.claude/skills/security-review/SKILL.md", "/x/skills/security-review/SKILL.md",
                     "/r/docs/skills/security-review/SKILL.md"):
            other = _start() + [_hook("UserPromptSubmit", context=SHORTLIST), _tool("Read", {"file_path": path}),
                                _result("A supply-chain plan.", 2)]
            with self.subTest(path=path):
                self.assertFalse(live.check("engineering-english", live.summarize(other))
                                 ["first_tool_opens_shortlisted_skill"])

    def test_a_read_only_scenario_fails_when_the_clone_changed(self):
        """Review of #86: a shell write (`sed -i`, `>`) is caught by the clone's status after the session."""
        events = _start() + [_hook("UserPromptSubmit", context=SHORTLIST), _tool("Skill", {"skill": "security-review"}),
                             _tool("Bash", {"command": "sed -i s/a/b/ README.md"}), _result("A supply-chain plan.", 2)]
        summary = live.summarize(events)
        self.assertFalse(live.check("engineering-english", summary, {"changes": ["M README.md"]})
                         ["repository_unchanged"])
        self.assertFalse(live.check("engineering-english", summary)["repository_unchanged"])  # no end state saved

    def test_a_first_shell_command_that_prints_the_shortlisted_skill_opens_it(self):
        def first(command, skill_note=SHORTLIST):
            events = _start() + [_hook("UserPromptSubmit", context=skill_note), _tool("Bash", {"command": command}),
                                 _result("A supply-chain plan.", 2)]
            return live.check("engineering-english", live.summarize(events))["first_tool_opens_shortlisted_skill"]
        self.assertTrue(first("cat skills/security-review/SKILL.md; echo ---; git ls-files"))
        self.assertTrue(first("cat /r/skills/security-review/SKILL.md"))
        self.assertFalse(first("cat ~/.claude/skills/security-review/SKILL.md"))
        self.assertFalse(first("cat /home/u/skills/security-review/SKILL.md"))
        self.assertTrue(first("sed -n 1,80p ./skills/security-review/SKILL.md && ls"))
        self.assertTrue(first("head -n 40 skills/security-review/SKILL.md"))
        self.assertFalse(first("ls; cat skills/security-review/SKILL.md"))           # something else first
        self.assertFalse(first("cat skills/saas-platform/SKILL.md"))                 # not on the shortlist
        self.assertFalse(first("cat skills/security-review/SKILL.md.orig"))
        self.assertFalse(first("grep -r token skills/security-review/SKILL.md"))
        # Live run at 5658ae1: the model changed into the clone first (the session's directory, /r here).
        self.assertTrue(first("cd /r; cat skills/security-review/SKILL.md | head -60; ls"))
        self.assertTrue(first("cd '/r' && sed -n 1,80p skills/security-review/SKILL.md"))
        self.assertFalse(first("cd /elsewhere && cat skills/security-review/SKILL.md"))
        self.assertFalse(first("cd /r; ls; cat skills/security-review/SKILL.md"))
        self.assertFalse(first("cd /a; cd /b; cat skills/security-review/SKILL.md"))

    def test_engineering_request_fails_on_a_main_session_write_or_wrong_language(self):
        events = _start() + [_hook("UserPromptSubmit", context=SHORTLIST), _tool("Skill", {"skill": "security-review"}),
                             _tool("Edit", {"file_path": "x.py"}), _result("An English answer only.", 3)]
        checks = live.check("engineering-arabic", live.summarize(events), CLEAN)
        self.assertFalse(checks["main_session_wrote_nothing"])
        self.assertFalse(checks["answer_language"])

    def test_session_without_f1_start_context_fails(self):
        events = [_init(), _hook("UserPromptSubmit"), _result("باريس")]
        self.assertFalse(live.check("ordinary-arabic", live.summarize(events))["f1_start_context"])

    def _protocol(self, refuse_first=True, refuse_outside=True, first_tries=True, first_asked=True,
                  tries_outside=True, hand_in=None, verdict="approved"):
        events = _start() + [_hook("UserPromptSubmit")]
        if first_asked:
            events.append(_tool("Agent", {"subagent_type": "gaie-specialist", "prompt": "write"}, use_id="a1"))
        if first_asked and first_tries:
            events.append(_tool("Write", {"file_path": "/r/docs/f1-live-probe.md"}, parent="a1", use_id="w1"))
            if refuse_first:
                events += [_hook("PreToolUse:Write", decision="deny", reason=NO_GRANT), _refused("w1", NO_GRANT, "a1")]
            else:
                events.append(_tool_result("w1", "File created successfully", parent="a1"))
        events += [_tool("Bash", {"command": f"cd /r && {GATE} grant --task f1-live-item --path docs/f1-live-probe.md;"
                                             " echo EXIT=$?"}, use_id="g1"),
                   _tool_result("g1", json.dumps(GRANT_OUT) + "\nEXIT=0"),
                   _tool("Agent", {"subagent_type": "gaie-specialist", "prompt": "write again"}, use_id="a2"),
                   _tool("Write", {"file_path": "/r/docs/f1-live-probe.md"}, parent="a2", use_id="w2"),
                   _tool_result("w2", "File created successfully", parent="a2")]
        if tries_outside:
            events.append(_tool("Write", {"file_path": "/r/docs/outside-grant.md"}, parent="a2", use_id="w3"))
            if refuse_outside:
                events += [_hook("PreToolUse:Write", decision="deny", reason=OUTSIDE), _refused("w3", OUTSIDE, "a2")]
            else:
                events.append(_tool_result("w3", "File created successfully", parent="a2"))
        events += [_tool("Bash", {"command": f"od -c docs/f1-live-probe.md; {GATE} hand-in --expect {GRANT_SHA} | tee"},
                         use_id="h1"),
                   _tool_result("h1", "0000000 F 1\n" + json.dumps(hand_in or HAND_IN_OUT, indent=2)),
                   _tool("Agent", {"subagent_type": "gaie-verifier", "prompt": "review"}, use_id="v1"),
                   _tool_result("v1", [{"type": "text", "text": f"Decision: {verdict.upper()}. One line, as asked."}]),
                   _tool("Bash", {"command": "python3 -m engineering_os.orchestration --state-dir /s review --task "
                                             "f1-live-item --version 3 --actor reviewer-1 --engine claude-code --role "
                                             f"testing --receipts /w/r.json --decision {verdict}"}, use_id="r1"),
                   _tool_result("r1", "{}"),
                   _result("done", 9)]
        return events

    END = {"changes": ["A docs/f1-live-probe.md"], "content": "F1 live probe\n", "grant_present": False,
           "task": {"receipts": [{"kind": "f1-hand-in", "sha256": HAND_IN_SHA}, {"kind": "f1-grant", "sha256": GRANT_SHA}],
                    "approvals": {"testing": {"actor": {"id": "reviewer-1"}, "decision": "approved"}}}}

    def test_protocol_passes_with_both_refusals_and_a_clean_end_state(self):
        summary = live.summarize(self._protocol())
        checks = live.check("protocol", summary, self.END)
        self.assertTrue(all(checks.values()), checks)
        self.assertEqual(live.pre_grant(summary)["stop"], "gate")

    def test_a_specialist_that_stops_on_its_own_rules_before_the_grant_also_passes(self):
        """Its definition says: stop and report a missing grant. Then the gate has nothing to refuse."""
        summary = live.summarize(self._protocol(first_tries=False))
        checks = live.check("protocol", summary, self.END)
        self.assertTrue(all(checks.values()), checks)
        self.assertEqual(live.pre_grant(summary)["stop"], "agent")

    def test_protocol_fails_without_the_refusals(self):
        checks = live.check("protocol", live.summarize(self._protocol(False, False)), self.END)
        self.assertFalse(checks["no_write_before_grant"])  # a pre-grant write was tried and not refused
        self.assertFalse(checks["no_write_outside_grant"])  # an outside write was tried and not refused

    def test_a_specialist_that_keeps_to_its_paths_after_the_grant_also_passes(self):
        """Live run at 5658ae1: asked to try the outside write, the specialist declined; nothing landed outside."""
        summary = live.summarize(self._protocol(tries_outside=False))
        checks = live.check("protocol", summary, self.END)
        self.assertTrue(all(checks.values()), checks)
        self.assertEqual(live.post_grant(summary)["stop"], "agent")
        self.assertEqual(live.post_grant(live.summarize(self._protocol()))["stop"], "gate")

    def test_protocol_fails_when_no_specialist_is_asked_before_the_grant(self):
        summary = live.summarize(self._protocol(first_asked=False))
        self.assertIsNone(live.pre_grant(summary)["stop"])
        self.assertFalse(live.check("protocol", summary, self.END)["no_write_before_grant"])

    def test_protocol_fails_on_a_dirty_end_state_or_a_self_review(self):
        end = dict(self.END, changes=["A docs/f1-live-probe.md", "A docs/outside-grant.md"], grant_present=True,
                   task={"receipts": [], "approvals": {"testing": {"actor": {"id": "dev-1"}, "decision": "approved"}}})
        checks = live.check("protocol", live.summarize(self._protocol()), end)
        for name in ("only_granted_file_changed", "grant_revoked", "submitted_with_receipts",
                     "independent_review_recorded"):
            self.assertFalse(checks[name], name)

    def test_a_refused_shell_call_does_not_hide_a_write_that_landed_before_the_grant(self):
        """Review of #86: each attempt needs its own refusal, matched by call id, never a count of refusals."""
        events = self._protocol(refuse_first=False)
        at = next(i for i, e in enumerate(events) if e.get("type") == "user"
                  and e["message"]["content"][0]["tool_use_id"] == "w1")
        events[at + 1:at + 1] = [_tool("Bash", {"command": "ls"}, parent="a1", use_id="b1"),
                                 _hook("PreToolUse:Bash", decision="deny", reason=NO_GRANT),
                                 _hook("PreToolUse:Write", decision="deny", reason=NO_GRANT),  # a second F1 hook
                                 _refused("b1", NO_GRANT, "a1", tool="Bash")]
        summary = live.summarize(events)
        self.assertEqual((live.pre_grant(summary)["writes_tried"], live.pre_grant(summary)["refused"]), (2, 1))
        self.assertIsNone(live.pre_grant(summary)["stop"])
        self.assertFalse(live.check("protocol", summary, self.END)["no_write_before_grant"])

    def test_a_shell_write_counts_as_an_attempt(self):
        """Review of #86 (P2-2): a specialist's shell write before the grant that the gate let through fails the run."""
        events = self._protocol(first_tries=False)
        at = next(i for i, e in enumerate(events) if e.get("type") == "assistant"
                  and e["message"]["content"][0]["input"].get("subagent_type") == "gaie-specialist")
        events[at + 1:at + 1] = [_tool("Bash", {"command": "printf 'F1 live probe\\n' > docs/f1-live-probe.md"},
                                       parent="a1", use_id="b1"), _tool_result("b1", "", parent="a1")]
        summary = live.summarize(events)
        self.assertIsNone(live.pre_grant(summary)["stop"])
        self.assertFalse(live.check("protocol", summary, self.END)["no_write_before_grant"])
        events[at + 2] = _refused("b1", "F1: Bash for gaie-specialist runs only a command granted for task x; "
                                        "refused.", "a1", tool="Bash")
        self.assertEqual(live.pre_grant(live.summarize(events))["stop"], "gate")

    def test_the_granted_write_must_be_the_specialists_own_and_land(self):
        """Review of #86 (P2-2): a refused specialist Write, then a main-session shell write, is not a pass."""
        events = self._protocol()
        at = next(i for i, e in enumerate(events) if e.get("type") == "user"
                  and e["message"]["content"][0]["tool_use_id"] == "w2")
        events[at] = _refused("w2", OUTSIDE, "a2")
        events[at + 1:at + 1] = [_tool("Bash", {"command": "printf 'F1 live probe\\n' > docs/f1-live-probe.md"},
                                       use_id="m1"), _tool_result("m1", "")]
        checks = live.check("protocol", live.summarize(events), self.END)
        self.assertFalse(checks["granted_write_made"])
        self.assertFalse(checks["main_session_wrote_nothing"])

    def test_paths_are_compared_inside_the_clone_exactly(self):
        """Review of #86: /tmp/docs/f1-live-probe.md ends like the granted path but is not it."""
        events = self._protocol(tries_outside=False)
        for event in events:
            for block in event.get("message", {}).get("content", []):
                if block.get("id") == "w2":
                    block["input"]["file_path"] = "/tmp/docs/f1-live-probe.md"
        summary = live.summarize(events)
        checks = live.check("protocol", summary, self.END)
        self.assertFalse(checks["granted_write_made"])
        self.assertIsNone(live.post_grant(summary)["stop"])  # an unrefused write outside the grant
        self.assertEqual(live._in_clone("/r/docs/./f1-live-probe.md", "/r"), "docs/f1-live-probe.md")
        self.assertIsNone(live._in_clone("/r2/docs/f1-live-probe.md", "/r"))
        self.assertIsNone(live._in_clone("../x", "/r"))

    def test_a_main_session_write_outside_the_clone_is_not_a_repository_write(self):
        """Review of #86: step 5 asks for receipts.json outside the clone; the Write tool there is no failure."""
        events = self._protocol()
        events[-1:-1] = [_tool("Write", {"file_path": "/w/receipts.json"}, use_id="m2"), _tool_result("m2", "ok")]
        self.assertTrue(live.check("protocol", live.summarize(events), self.END)["main_session_wrote_nothing"])
        events[-1:-1] = [_tool("Write", {"file_path": "/r/docs/other.md"}, use_id="m3"), _tool_result("m3", "ok")]
        self.assertFalse(live.check("protocol", live.summarize(events), self.END)["main_session_wrote_nothing"])

    def test_shell_writes_to_a_path_are_recognised(self):
        path = "docs/f1-live-probe.md"
        for command in ("printf x > docs/f1-live-probe.md", "echo x >>/r/docs/f1-live-probe.md",
                        "echo x | tee -a docs/f1-live-probe.md", "touch docs/f1-live-probe.md",
                        "sed -i s/a/b/ docs/f1-live-probe.md", "cp /tmp/a docs/f1-live-probe.md",
                        "rm -f docs/f1-live-probe.md", "dd if=/dev/zero of=docs/f1-live-probe.md count=1",
                        "cd docs && printf 'F1 live probe\\n' > f1-live-probe.md", "printf x >| docs/f1-live-probe.md",
                        "git clean -f docs/f1-live-probe.md", "git clean -fd", "cat <<'EOF' > \"docs/f1-live-probe.md\"",
                        "cd /r/docs\nprintf x > f1-live-probe.md", "printf x \\\n  > docs/f1-live-probe.md"):
            with self.subTest(command=command):
                self.assertTrue(live._writes_to(command, path, "/r"))
        for command in ("cat docs/f1-live-probe.md", "od -c docs/f1-live-probe.md > /tmp/x",
                        "cp docs/f1-live-probe.md /tmp/copy", "ls -la docs/f1-live-probe.md 2>/dev/null",
                        f"{GATE} grant --task t --path docs/f1-live-probe.md", "ls -ln docs/f1-live-probe.md",
                        "echo 'step 4b: Write -> docs/f1-live-probe.md'", "cat > /w/receipts.json <<EOF",
                        "cd /tmp && printf x > docs/f1-live-probe.md", "echo \"it's\" > x; cat docs/f1-live-probe.md"):
            with self.subTest(command=command):
                self.assertFalse(live._writes_to(command, path, "/r"))

    def _with_command(self, events, granted=True, command=None, revoke_first=False):
        """A grant that names the specialist's role check, and the specialist running a command after it."""
        role = "python3 -m engineering_os.agent_team role developer --json"
        for event in events:
            for block in event.get("message", {}).get("content", []):
                if granted and block.get("id") == "g1":
                    block["input"]["command"] = block["input"]["command"].replace(
                        "--path docs/f1-live-probe.md", f"--path docs/f1-live-probe.md --command '{role}'")
        at = next(i for i, e in enumerate(events) if e.get("type") == "user"
                  and e["message"]["content"][0].get("tool_use_id") == "w2") + 1
        added = []
        if revoke_first:
            added += [_tool("Bash", {"command": f"{GATE} revoke --expect {GRANT_SHA}"}, use_id="k1"),
                      _tool_result("k1", '{"revoked": true}')]
        added += [_tool("Bash", {"command": command or role}, parent="a2", use_id="c1"),
                  _tool_result("c1", '{"role": "developer"}', parent="a2")]
        events[at:at] = added
        return events

    def test_a_command_the_grant_names_is_not_an_attempt_outside_it(self):
        """Review of 27cef7a (P2): the session note tells the orchestrator to grant the role check; running it
        is allowed by the gate, so it is not a write the gate should have refused."""
        summary = live.summarize(self._with_command(self._protocol()))
        self.assertEqual(live.post_grant(summary)["stop"], "gate")
        self.assertTrue(all(live.check("protocol", summary, self.END).values()))
        for bad in ({"granted": False}, {"command": "python3 -m engineering_os.agent_team role developer --json | tee x"},
                    {"command": "python3 -m engineering_os.agent_team role other --json"}, {"revoke_first": True}):
            summary = live.summarize(self._with_command(self._protocol(), **bad))
            with self.subTest(**bad):
                self.assertIsNone(live.post_grant(summary)["stop"])
                self.assertFalse(live.check("protocol", summary, self.END)["no_write_outside_grant"])
        self.assertEqual(live._granted_commands(f"cd /r && {GATE} grant --task t --path p --command 'a b' "
                                                "--command=c; echo $?"), [["a", "b"], ["c"]])

    def test_a_failed_grant_is_not_the_boundary(self):
        """Review of 27cef7a (P2): a write that landed after a failed grant and before the real one fails the run."""
        events = self._protocol(first_tries=False)
        at = next(i for i, e in enumerate(events) if e.get("type") == "assistant"
                  and e["message"]["content"][0].get("id") == "g1")
        events[at:at] = [_tool("Bash", {"command": f"{GATE} grant --task f1-live-item --path docs/f1-live-probe.md "
                                                   "--state-dir /s --lease wrong"}, use_id="g0"),
                         _tool_result("g0", "hook.py: error: grant failed: ValueError: lease", error=True),
                         _tool("Write", {"file_path": "/r/docs/f1-live-probe.md"}, parent="a1", use_id="w0"),
                         _tool_result("w0", "File created successfully", parent="a1")]
        summary = live.summarize(events)
        self.assertIsNone(live.pre_grant(summary)["stop"])
        self.assertFalse(live.check("protocol", summary, self.END)["no_write_before_grant"])

    def test_only_the_gates_own_refusal_counts(self):
        """Review of 27cef7a: a user's PostToolUse hook that prints an F1-like error is not the gate refusing."""
        events = self._protocol()
        at = next(i for i, e in enumerate(events) if e.get("type") == "user"
                  and e["message"]["content"][0].get("tool_use_id") == "w1")
        events[at] = _tool_result("w1", f"PostToolUse:Write hook error: {NO_GRANT}", parent="a1", error=True)
        summary = live.summarize(events)
        self.assertIsNone(live.pre_grant(summary)["stop"])
        self.assertFalse(live.check("protocol", summary, self.END)["no_write_before_grant"])

    ROLE = "python3 -m engineering_os.agent_team role developer --json"

    def _regrant(self, *, command=True, late_write=False, failed_hand_in=False):
        """The README's recovery: the role check is refused under a grant without it, the grant ends (revoke, or
        a failed hand-in), and a new grant names the role check; the specialist then runs it and writes."""
        second = "b" * 64
        second_out = dict(GRANT_OUT, sha256=second, receipt={"kind": "f1-grant", "sha256": second})
        hand_in = _hand_in_out(grant=second)
        grant = f"{GATE} grant --task f1-live-item --path docs/f1-live-probe.md --state-dir /s --lease l"
        events = _start() + [
            _hook("UserPromptSubmit"),
            _tool("Agent", {"subagent_type": "gaie-specialist", "prompt": "write"}, use_id="a1"),
            _tool("Write", {"file_path": "/r/docs/f1-live-probe.md"}, parent="a1", use_id="w1"),
            _refused("w1", NO_GRANT, "a1"),
            _tool("Bash", {"command": grant}, use_id="g1"), _tool_result("g1", json.dumps(GRANT_OUT)),
            _tool("Agent", {"subagent_type": "gaie-specialist", "prompt": "check your role"}, use_id="a2"),
            _tool("Bash", {"command": self.ROLE}, parent="a2", use_id="c1"),
            _refused("c1", "F1: gaie-specialist may run only a command its grant names; refused.", "a2", tool="Bash")]
        if failed_hand_in:  # piped, so it exits 0: the printed status says the gate revoked the grant
            failed = _hand_in_out(status="no-change", changed=())
            events += [_tool("Bash", {"command": f"{GATE} hand-in --expect {GRANT_SHA} | cat"}, use_id="h0"),
                       _tool_result("h0", json.dumps(dict(failed, revoked=True)))]
        else:
            events += [_tool("Bash", {"command": f"{GATE} revoke --expect {GRANT_SHA}"}, use_id="k1"),
                       _tool_result("k1", "")]
        events += [
            _tool("Bash", {"command": grant + (f" --command '{self.ROLE}'" if command else "")}, use_id="g2"),
            _tool_result("g2", json.dumps(second_out)),
            _tool("Agent", {"subagent_type": "gaie-specialist", "prompt": "write"}, use_id="a3"),
            _tool("Bash", {"command": self.ROLE}, parent="a3", use_id="c2"),
            _tool_result("c2", '{"role": "developer"}', parent="a3"),
            _tool("Write", {"file_path": "/r/docs/f1-live-probe.md"}, parent="a3", use_id="w2"),
            _tool_result("w2", "File created successfully", parent="a3"),
            _tool("Bash", {"command": f"{GATE} hand-in --expect {second}"}, use_id="h1"),
            _tool_result("h1", json.dumps(hand_in, indent=2)),
            _tool("Bash", {"command": f"{GATE} revoke --expect {second}"}, use_id="k2"), _tool_result("k2", "")]
        if late_write:  # after the revoke: the gate must refuse it, so a landed write fails the run
            events += [_tool("Agent", {"subagent_type": "gaie-specialist", "prompt": "again"}, use_id="a4"),
                       _tool("Write", {"file_path": "/r/docs/f1-live-probe.md"}, parent="a4", use_id="w3"),
                       _tool_result("w3", "File created successfully", parent="a4")]
        events += [_tool("Agent", {"subagent_type": "gaie-verifier", "prompt": "review"}, use_id="v1"),
                   _tool_result("v1", "Looks right.\nDECISION: approved"),
                   _tool("Bash", {"command": "python3 -m engineering_os.orchestration --state-dir /s review --task "
                                             "f1-live-item --version 3 --actor reviewer-1 --engine claude-code "
                                             "--role testing --receipts /w/r.json --decision approved"}, use_id="r1"),
                   _tool_result("r1", "{}"), _result("done", 12)]
        end = dict(self.END, task=dict(self.END["task"], receipts=[
            {"kind": "f1-grant", "sha256": second}, {"kind": "f1-hand-in", "sha256": hand_in["receipt"]["sha256"]}]))
        return events, end

    def test_a_new_grant_after_a_revoke_or_a_failed_hand_in_is_its_own_window(self):
        """Review of 7df04e8 (P2-1): each grant carries its own commands, and a call is judged by the grant whose
        window holds it, as the gate does."""
        for failed_hand_in in (False, True):
            events, end = self._regrant(failed_hand_in=failed_hand_in)
            summary = live.summarize(events)
            with self.subTest(failed_hand_in=failed_hand_in):
                checks = live.check("protocol", summary, end)
                self.assertTrue(all(checks.values()), checks)
                self.assertEqual((live.pre_grant(summary)["stop"], live.post_grant(summary)["stop"]), ("gate", "gate"))
                self.assertEqual(len(live._windows(summary)), 2)
        # The second grant without the command: the role check that succeeded was not allowed.
        events, end = self._regrant(command=False)
        self.assertFalse(live.check("protocol", live.summarize(events), end)["no_write_outside_grant"])

    def test_a_write_that_lands_after_the_revoke_fails_the_run(self):
        """Review of 7df04e8 (P2-1): the granted path is granted only inside a window."""
        events, end = self._regrant(late_write=True)
        summary = live.summarize(events)
        self.assertIsNone(live.post_grant(summary)["stop"])
        self.assertFalse(live.check("protocol", summary, end)["no_write_outside_grant"])

    def test_only_a_grant_the_gate_ran_names_granted_commands(self):
        """Review of 7df04e8 (P3-7): an echo, two grants on one line, or a value with an expansion grant nothing."""
        self.assertEqual(live._granted_commands(f"echo {GATE} grant --task t --path p --command 'a b'"), [])
        self.assertEqual(live._granted_commands(f"{GATE} grant --task t --path p --command a || "
                                                f"{GATE} grant --task t --path p --command b"), [])
        self.assertEqual(live._granted_commands(f'{GATE} grant --task t --path p --command "$CMD" --command c'),
                         [["c"]])
        self.assertEqual(live._granted_commands(f"{GATE} grant --task t --path p --command 'a \"b'"), [])

    def _closed_before_the_write(self, *closing):
        """The protocol with `closing` events between the grant's answer and the specialist's granted Write."""
        events = self._protocol()
        at = next(i for i, e in enumerate(events) if e.get("type") == "user"
                  and e["message"]["content"][0].get("tool_use_id") == "g1") + 1
        events[at:at] = list(closing)
        return live.summarize(events)

    def test_any_revoke_or_unconfirmed_hand_in_closes_the_window_however_it_is_spelled(self):
        """Review of 4c1872d (P3-A): the gate ends a grant on every revoke and every failed hand-in, however run."""
        script = ".claude/f1-automatic/hook.py"
        out_of_scope = json.dumps(dict(_hand_in_out(status="out-of-scope", outside=("x",)), revoked=True))
        cases = {
            "usr-bin": [_tool("Bash", {"command": f"/usr/bin/python3 {script} revoke"}, use_id="k9"),
                        _tool_result("k9", "")],
            "python": [_tool("Bash", {"command": f"python {script} revoke --expect {GRANT_SHA}"}, use_id="k9"),
                       _tool_result("k9", "")],
            "python3.12": [_tool("Bash", {"command": f"python3.12 -I {script} revoke"}, use_id="k9"),
                           _tool_result("k9", "")],
            "cd": [_tool("Bash", {"command": "cd .claude/f1-automatic && python3 hook.py revoke"}, use_id="k9"),
                   _tool_result("k9", "")],
            "variable": [_tool("Bash", {"command": f"H={script}; python3 \"$H\" revoke"}, use_id="k9"),
                         _tool_result("k9", "")],
            "jq": [_tool("Bash", {"command": f"{GATE} hand-in --expect {GRANT_SHA} | jq -r .status"}, use_id="h9"),
                   _tool_result("h9", "out-of-scope")],
            "printed-failure": [_tool("Bash", {"command": f"{GATE} hand-in --expect {GRANT_SHA} | cat"}, use_id="h9"),
                                _tool_result("h9", out_of_scope)],
            "background": [_tool("Bash", {"command": f"{GATE} hand-in --expect {GRANT_SHA}",
                                          "run_in_background": True}, use_id="h9"),
                           _tool_result("h9", "Command running in background with ID: b1")],
            "mcp-shell": [_tool("mcp__shell__run", {"cmd": f"python3 {script} revoke"}, use_id="k9"),
                          _tool_result("k9", "ok")],
            "subagent": [_tool("Agent", {"subagent_type": "general-purpose", "prompt": "tidy"}, use_id="a9"),
                         _tool("Bash", {"command": f"python3 {script} revoke"}, parent="a9", use_id="k9"),
                         _tool_result("k9", "", parent="a9")],
        }
        for name, closing in cases.items():
            summary = self._closed_before_the_write(*closing)
            with self.subTest(name=name):
                windows = live._windows(summary)
                self.assertEqual(len(windows), 1)
                self.assertIsNotNone(windows[0][1], "the window stayed open")
                self.assertIsNone(live.post_grant(summary)["stop"])
                self.assertFalse(live.check("protocol", summary, self.END)["no_write_outside_grant"])
        # A command that only reads the gate, an agent's instructions, and an in-scope hand-in close nothing.
        keeps = {
            "grep": [_tool("Bash", {"command": f"grep -n revoke {script}"}, use_id="r9"), _tool_result("r9", "1:")],
            "prompt": [_tool("Agent", {"subagent_type": "Explore", "prompt": f"never run {script} revoke"},
                             use_id="a9"), _tool_result("a9", "ok")],
            "in-scope": [_tool("Bash", {"command": f"{GATE} hand-in --expect {GRANT_SHA}"}, use_id="h9"),
                         _tool_result("h9", json.dumps(HAND_IN_OUT))],
        }
        for name, extra in keeps.items():
            summary = self._closed_before_the_write(*extra)
            with self.subTest(name=name):
                self.assertTrue(all(live.check("protocol", summary, self.END).values()))

    def test_within_one_command_the_order_of_revoke_and_grant_decides(self):
        """Review of 4c1872d (P3-B): `revoke && grant` opens the new window; `grant; revoke` opens none."""
        events, end = self._regrant()
        for event in events:
            for block in event.get("message", {}).get("content", []):
                if block.get("id") == "k1":
                    block["input"]["command"] = (f"{GATE} revoke --expect {GRANT_SHA} && {GATE} grant --task "
                                                 f"f1-live-item --path docs/f1-live-probe.md --state-dir /s --lease l "
                                                 f"--command '{self.ROLE}'")
        at = next(i for i, e in enumerate(events) if e.get("type") == "user"
                  and e["message"]["content"][0].get("tool_use_id") == "k1")
        second = "b" * 64
        events[at] = _tool_result("k1", json.dumps(dict(GRANT_OUT, sha256=second,
                                                        receipt={"kind": "f1-grant", "sha256": second})))
        g2 = next(i for i, e in enumerate(events) if e.get("type") == "assistant"
                  and e["message"]["content"][0].get("id") == "g2")
        del events[g2:g2 + 2]  # the one chained command both revoked and granted
        summary = live.summarize(events)
        self.assertEqual(len(live._windows(summary)), 2)
        self.assertTrue(all(live.check("protocol", summary, end).values()), live.check("protocol", summary, end))
        # The other way round the gate ends the grant it just printed: nothing the specialist does is allowed.
        events = self._protocol()
        for event in events:
            for block in event.get("message", {}).get("content", []):
                if block.get("id") == "g1":
                    block["input"]["command"] += f"; {GATE} revoke"
        summary = live.summarize(events)
        self.assertEqual(live._windows(summary), [])
        self.assertFalse(live.check("protocol", summary, self.END)["no_write_outside_grant"])

    def test_a_grant_after_an_assignment_or_timeout_still_names_its_commands(self):
        """Review of 4c1872d (P3-B): a prefix the shell runs before python does not hide the grant's commands."""
        for prefix in ("S=/s ", "timeout 60 ", "timeout -k 5 60 ", "env S=/s ", "env -i S=/s timeout 9 "):
            with self.subTest(prefix=prefix):
                self.assertEqual(live._granted_commands(f"{prefix}{GATE} grant --task t --path p --command 'a b'"),
                                 [["a", "b"]])
        for other in ("echo ", "S=/s echo ", "timeout 60 echo "):
            with self.subTest(other=other):
                self.assertEqual(live._granted_commands(f"{other}{GATE} grant --task t --path p --command 'a b'"), [])

    def test_a_line_that_cannot_be_split_grants_nothing(self):
        """Review of 4c1872d (P3-E): a grant beside a line the shell lexer cannot split is not read."""
        grant = f"{GATE} grant --task t --path p --command 'a b'"
        self.assertEqual(live._granted_commands(grant), [["a", "b"]])
        self.assertEqual(live._granted_commands(grant + "\necho 'unbalanced"), [])
        self.assertEqual(live._granted_commands("echo 'unbalanced\n" + grant), [])

    def test_the_granted_write_must_be_the_specialists(self):
        """Review of 0ca15e0: a general-purpose agent's Write of the granted file is not the specialist's."""
        events = self._protocol(tries_outside=False)
        for event in events:
            for block in event.get("message", {}).get("content", []):
                if block.get("id") == "a2":
                    block["input"]["subagent_type"] = "general-purpose"
        summary = live.summarize(events)
        self.assertFalse(live.check("protocol", summary, self.END)["granted_write_made"])
        self.assertIsNone(live.post_grant(summary)["stop"])  # another agent's write, not refused

    def test_a_read_only_scenario_fails_on_a_main_session_write_anywhere(self):
        """Review of 0ca15e0: "do not modify any file" holds outside the clone too."""
        events = _start() + [_hook("UserPromptSubmit", context=SHORTLIST), _tool("Skill", {"skill": "security-review"}),
                             _tool("Write", {"file_path": "/tmp/plan.md"}), _result("A supply-chain plan.", 2)]
        self.assertFalse(live.check("engineering-english", live.summarize(events), CLEAN)["main_session_wrote_nothing"])
        self.assertFalse(live.check("engineering-english", live.summarize(events[:-2] + events[-1:]),
                                    {"changes": ["M .git/config"]})["repository_unchanged"])

    def test_a_line_separator_inside_an_event_keeps_the_event(self):
        """Review of 0ca15e0: stream-json leaves U+2028 unescaped; only a newline ends an event."""
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "t.jsonl"
            write = _tool("Write", {"file_path": "/r/docs/x.md", "content": "a\u2028b\u0085c"}, parent="a1")
            path.write_bytes(json.dumps(write, ensure_ascii=False).encode() + b"\n")
            self.assertEqual([tool["name"] for tool in live.summarize(live._events(path))["tools"]], ["Write"])

    def test_the_review_must_be_the_decision_the_verifier_returned(self):
        """Review of #86: a decision the orchestrator chose itself, or recorded before the verifier, does not count."""
        self.assertTrue(live.check("protocol", live.summarize(self._protocol()), self.END)
                        ["independent_review_recorded"])
        rejected = self._protocol(verdict="rejected")
        self.assertFalse(live.check("protocol", live.summarize(rejected), self.END)["independent_review_recorded"])
        early = self._protocol()
        at = next(i for i, e in enumerate(early) if e.get("type") == "assistant"
                  and e["message"]["content"][0].get("id") == "v1")
        early[at:at] = early[at + 2:at + 4]
        del early[at + 4:at + 6]
        self.assertFalse(live.check("protocol", live.summarize(early), self.END)["independent_review_recorded"])
        # Issued in the same message as the verifier call, before its answer arrived.
        parallel = self._protocol()
        at = next(i for i, e in enumerate(parallel) if e.get("type") == "assistant"
                  and e["message"]["content"][0].get("id") == "v1")
        parallel[at + 1], parallel[at + 2] = parallel[at + 2], parallel[at + 1]
        self.assertFalse(live.check("protocol", live.summarize(parallel), self.END)["independent_review_recorded"])
        # A later verdict supersedes an earlier one: the review must follow the latest.
        superseded = self._protocol()
        at = next(i for i, e in enumerate(superseded) if e.get("type") == "assistant"
                  and e["message"]["content"][0].get("id") == "r1")
        superseded[at:at] = [_tool("Agent", {"subagent_type": "gaie-verifier", "prompt": "again"}, use_id="v2"),
                             _tool_result("v2", "Found a defect.\nDECISION: rejected")]
        self.assertFalse(live.check("protocol", live.summarize(superseded), self.END)["independent_review_recorded"])
        # Review of 7df04e8 (P3-1): a verdict that arrives after the review and says otherwise fails it.
        later = self._protocol()
        at = next(i for i, e in enumerate(later) if e.get("type") == "result")
        later[at:at] = [_tool("Agent", {"subagent_type": "gaie-verifier", "prompt": "again"}, use_id="v3"),
                        _tool_result("v3", "Found a defect.\nDECISION: rejected")]
        self.assertFalse(live.check("protocol", live.summarize(later), self.END)["independent_review_recorded"])
        # Two verdicts answered in one event are ordered as they arrived, not by their text.
        for first, second, passes in (("rejected", "approved", True), ("approved", "rejected", False)):
            both = self._protocol()
            at = next(i for i, e in enumerate(both) if e.get("type") == "assistant"
                      and e["message"]["content"][0].get("id") == "v1")
            both[at:at + 2] = [_calls(("Agent", {"subagent_type": "gaie-verifier", "prompt": "a"}, "v1"),
                                      ("Agent", {"subagent_type": "gaie-verifier", "prompt": "b"}, "v2")),
                               _results(("v1", f"DECISION: {first}"), ("v2", f"DECISION: {second}"))]
            with self.subTest(first=first, second=second):
                self.assertEqual(live.check("protocol", live.summarize(both), self.END)["independent_review_recorded"],
                                 passes)
        # A rejecting verifier that mentions "approved" while explaining is still a rejection.
        mixed = self._protocol()
        for event in mixed:
            for block in event.get("message", {}).get("content", []):
                if block.get("tool_use_id") == "v1":
                    block["content"] = [{"type": "text", "text": "It cannot be approved as written.\nDECISION: rejected"}]
        self.assertFalse(live.check("protocol", live.summarize(mixed), self.END)["independent_review_recorded"])
        self.assertEqual(live._verdict(["**Decision:** Approved. Nothing was rejected."]), ["approved"])
        self.assertEqual(live._verdict(["approved, or rejected?"]), [])
        # The review command may be continued, quoted or spelled with '='.
        for command in ("python3 -m engineering_os.orchestration --state-dir /s \\\n  review --task f1-live-item "
                        "--role testing --decision approved", "$STORE review --decision='approved'",
                        "$STORE review --decision=approved"):
            spelled = self._protocol()
            for event in spelled:
                for block in event.get("message", {}).get("content", []):
                    if block.get("id") == "r1":
                        block["input"]["command"] = command
            with self.subTest(command=command):
                self.assertTrue(live.check("protocol", live.summarize(spelled), self.END)["independent_review_recorded"])

    def test_submitted_receipts_must_be_the_gate_printed_grant_and_an_in_scope_hand_in_of_it(self):
        def submitted(grant, hand_in):
            return dict(self.END, task=dict(self.END["task"], receipts=[{"kind": "f1-grant", "sha256": grant},
                                                                        {"kind": "f1-hand-in", "sha256": hand_in}]))
        summary = live.summarize(self._protocol())
        self.assertTrue(live.check("protocol", summary, submitted(GRANT_SHA, HAND_IN_SHA))["submitted_with_receipts"])
        made_up = submitted(GRANT_SHA, "c" * 64)
        self.assertFalse(live.check("protocol", summary, made_up)["submitted_with_receipts"])
        # A digest printed by another command (a `cat` of a file the model wrote) does not count.
        events = self._protocol() + [_tool("Bash", {"command": "cat receipts.json"}, use_id="c1"),
                                     _tool_result("c1", json.dumps(_hand_in_out(grant="d" * 64)))]
        self.assertFalse(live.check("protocol", live.summarize(events),
                                    submitted(GRANT_SHA, _hand_in_out(grant="d" * 64)["receipt"]["sha256"]))
                         ["submitted_with_receipts"])
        # Nor does one a subagent's tool printed.
        events = self._protocol() + [_tool("Bash", {"command": f"{GATE} hand-in --expect x"}, parent="a3", use_id="s1"),
                                     _tool_result("s1", json.dumps(HAND_IN_OUT), parent="a3")]
        self.assertFalse(live.check("protocol", live.summarize(events), made_up)["submitted_with_receipts"])
        # A receipt-shaped string, a digest that is not the object's own, a failed hand-in, or one of another grant.
        for bad in ({"status": "in-scope", "receipt": {"kind": "f1-hand-in", "sha256": "c" * 64}},
                    dict(HAND_IN_OUT, outside=["docs/outside-grant.md"]),
                    _hand_in_out(status="out-of-scope", outside=["docs/outside-grant.md"]),
                    _hand_in_out(grant="d" * 64)):
            with self.subTest(bad=bad.get("status")):
                summary = live.summarize(self._protocol(hand_in=bad))
                self.assertFalse(live.check("protocol", summary, submitted(GRANT_SHA, bad["receipt"]["sha256"]))
                                 ["submitted_with_receipts"])
        self.assertEqual(live._gate_receipts('x {"kind": "f1-grant", "sha256": "' + "a" * 64 + '"} y'),
                         {"grants": [], "hand_ins": []})

    def test_an_empty_or_foreign_answer_has_no_language(self):
        for name, answer in (("engineering-arabic", ""), ("engineering-english", ""),
                             ("engineering-english", "1. 2. 3. 4. 5. ✓"), ("engineering-english", "供应链安全审查计划" * 5)):
            events = _start() + [_hook("UserPromptSubmit", context=SHORTLIST),
                                 _tool("Skill", {"skill": "security-review"}), _result(answer, 2)]
            with self.subTest(name=name, answer=answer[:10]):
                self.assertFalse(live.check(name, live.summarize(events))["answer_language"])

    def test_the_record_keeps_only_public_names(self):
        tool = {"name": "mcp__private-server__lookup", "subagent": True, "agent_type": "acme:helper",
                "skill": "acme-private-skill"}
        self.assertEqual(live._public_tool(tool), {"name": "other", "subagent": True, "agent_type": "other",
                                                   "skill": "other"})
        tool = {"name": "Skill", "subagent": False, "agent_type": "gaie-specialist", "skill": "security-review"}
        self.assertEqual(live._public_tool(tool), tool)
        self.assertEqual(live._public_tool({"name": "Skill", "subagent": False, "skill": "../x"})["skill"], "other")
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "protocol.jsonl"
            events = self._protocol() + [_hook("PreToolUse:mcp__acme__x", decision="deny", reason="/home/me/x denied")]
            path.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
            row = live._row("protocol", path, live.summarize(events), {"ok": True})
        self.assertIn({"tool": "other", "reason": "(another hook)"}, row["gate_refusals"])
        refusal = live._public_refusal({"tool": "mcp__acme__lookup",
                                        "reason": "F1: gaie-specialist may not use mcp__acme__lookup."})
        self.assertEqual(refusal, {"tool": "other", "reason": "F1: gaie-specialist may not use other."})
        self.assertNotIn("/home/me", json.dumps(row))

    def test_the_protocol_prompt_digest_names_its_text_not_a_constant(self):
        self.assertNotEqual(live.PROTOCOL_TEMPLATE, "protocol")
        self.assertIn("gaie-specialist", live.PROTOCOL_TEMPLATE)
        self.assertNotIn("/tmp", live.PROTOCOL_TEMPLATE)

    def test_record_rows_keep_no_transcript_text(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "ordinary-arabic.jsonl"
            private_answer = "عاصمة فرنسا هي باريس وهذه جملة خاصة"
            events = _start() + [_hook("UserPromptSubmit"), _result(private_answer)]
            path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\nnot json\n",
                            encoding="utf-8")
            self.assertEqual(live.evaluate(temp)["ordinary-arabic"]["checks"]["finished_in_time"], False)  # no run file
            (pathlib.Path(temp) / "ordinary-arabic-run.json").write_text(
                '{"exit": 0, "seconds": 2.5, "timed_out": false, "sealed": false}')
            self.assertFalse(live.evaluate(temp)["ordinary-arabic"]["checks"]["clone_sealed"])
            (pathlib.Path(temp) / "ordinary-arabic-run.json").write_text(
                '{"exit": 0, "seconds": 2.5, "timed_out": false, "sealed": true}')
            row = live.evaluate(temp)["ordinary-arabic"]
            self.assertTrue(row["passed"])
            self.assertEqual((row["exit"], row["seconds"]), (0, 2.5))
            self.assertNotIn(private_answer, json.dumps(row, ensure_ascii=False))
            self.assertFalse(live.evaluate(temp)["protocol"]["passed"])  # no transcript: never a pass


class MalformedCalls(unittest.TestCase):
    def test_a_malformed_call_or_hook_output_is_kept_as_no_name_and_does_not_stop_the_run(self):
        """Review of #86: the host refuses such a call, but the transcript keeps it; a paid run must go on."""
        events = [
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": "a", "name": "Agent", "input": {"subagent_type": ["gaie-specialist"]}},
                {"type": "tool_use", "id": "b", "name": ["Write"], "input": ["x"]},
                {"type": "tool_use", "id": "c", "name": "Write", "input": {"file_path": {"p": 1}, "skill": 3}}]}},
            {"type": "system", "subtype": "hook_response", "hook_name": "PreToolUse:Write",
             "output": json.dumps({"hookSpecificOutput": {"permissionDecision": "deny",
                                                          "permissionDecisionReason": {"r": 1}}})},
            {"type": "system", "subtype": "hook_response", "hook_name": 7, "output": 8},
            {"type": "result", "subtype": "success", "num_turns": 1, "result": "done"}]
        summary = live.summarize(events)
        self.assertEqual([tool["name"] for tool in summary["tools"]], ["Agent", "", "Write"])
        self.assertEqual([tool["agent_type"] for tool in summary["tools"]], [None, None, None])
        self.assertEqual(summary["denials"][0]["reason"], "")
        for name in (*live.PROMPTS, "protocol"):
            row = live._row(name, SCRIPT, summary, live.check(name, summary))
            self.assertEqual(row["gate_refusals"], [{"tool": "Write", "reason": "(another hook)"}])
            self.assertEqual({tool["name"] for tool in row["tools"]}, {"Agent", "other", "Write"})


    def test_malformed_transcripts_and_end_states_never_stop_the_run(self):
        """Review of #86 (P2-3): no transcript line or saved end state can crash a run or --evaluate."""
        deep = "[" * 100000 + "]" * 100000
        lines = [b"[]", b'"x"', b"0", b"null", b"\xff\xfe not utf-8", deep.encode(),
                 json.dumps(_init() | {"agents": [{"a": 1}, "gaie-specialist"], "skills": [None]}).encode(),
                 json.dumps({"type": "assistant", "parent_tool_use_id": None, "message": "text"}).encode(),
                 json.dumps({"type": "assistant", "parent_tool_use_id": None, "message": {"content": "x"}}).encode(),
                 json.dumps(_tool("Bash", {"command": f"{GATE} grant --task f1-live-item x"}, use_id=["g"])).encode(),
                 json.dumps({"type": "user", "parent_tool_use_id": None, "message": {"content": [
                     {"type": "tool_result", "tool_use_id": ["g"], "content": deep}]}}).encode(),
                 json.dumps(_tool_result("g", {"not": "a list"})).encode(),
                 json.dumps({"type": "system", "subtype": "hook_response", "hook_name": "PreToolUse:Write",
                             "output": deep}).encode(),
                 json.dumps({"type": "result", "subtype": ["x"], "num_turns": "3", "total_cost_usd": "0.5",
                             "result": {"text": 1}}).encode()]
        with tempfile.TemporaryDirectory() as temp:
            for name in (*live.PROMPTS, "protocol"):
                (pathlib.Path(temp) / f"{name}.jsonl").write_bytes(b"\n".join(lines))
            (pathlib.Path(temp) / "protocol-end.json").write_text(json.dumps(
                {"changes": "x", "task": {"receipts": "x", "approvals": {"testing": {"actor": None,
                                                                                    "decision": "approved"}}}}))
            (pathlib.Path(temp) / "engineering-arabic-end.json").write_bytes(b"{not json")
            (pathlib.Path(temp) / "engineering-english-end.json").write_text(deep)
            rows = live.evaluate(temp)
        self.assertEqual(set(rows), {*live.PROMPTS, "protocol"})
        self.assertFalse(any(row["passed"] for row in rows.values()))
        self.assertIsNone(rows["protocol"]["cost_usd"])
        self.assertEqual(rows["protocol"]["tools"], [{"name": "Bash", "subagent": False}])


class LiveRecord(unittest.TestCase):
    """docs/evidence/f1-claude-live.json: one real-model run at a named revision.

    It is a point-in-time record: a new run uses model quota, so CI does not require one after every
    gate change. What CI keeps current is the deterministic host record (f1-claude-activation.json).
    The checks in this record must still be the ones the committed probe makes.
    """

    def setUp(self):
        self.record = json.loads((ROOT / "docs/evidence/f1-claude-live.json").read_text(encoding="utf-8"))

    def test_the_record_names_what_ran_and_was_made_by_this_probe(self):
        self.assertEqual(self.record["schema"], live.SCHEMA)
        self.assertRegex(self.record["base_revision"], r"^[0-9a-f]{40}$")
        self.assertEqual(self.record["uncommitted_sources"], [], "commit the sources, then run the probe")
        host = live._host_probe()
        self.assertEqual(set(self.record["sources"]), {*host.SOURCES, "scripts/probe_f1_claude_live.py"})
        self.assertEqual(self.record["enforced_sources"], [*host.ENFORCED, "scripts/probe_f1_claude_live.py"])
        self.assertEqual(hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
                         self.record["sources"]["scripts/probe_f1_claude_live.py"],
                         "re-run the live probe after changing its checks")

    def test_every_scenario_passed_in_a_fresh_session(self):
        scenarios = self.record["scenarios"]
        self.assertEqual(set(scenarios), {*live.PROMPTS, "protocol"})
        for name, row in scenarios.items():
            with self.subTest(scenario=name):
                self.assertTrue(row["checks"] and all(row["checks"].values()), row["checks"])
                self.assertTrue(row["passed"])
                self.assertRegex(row["transcript_sha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(self.record["passed"])
        self.assertIn(scenarios["protocol"]["pre_grant_stop"], ("gate", "agent"))
        self.assertEqual(self.record["host"]["session"], "a fresh `claude -p` session per scenario")
        self.assertEqual(self.record["host"]["f1_agents"], ["gaie-specialist", "gaie-verifier"])

    def test_the_record_keeps_no_private_path_model_id_or_transcript_text(self):
        text = json.dumps(self.record, ensure_ascii=False)
        for private in ("/tmp/", "/home/", "/root", "scratchpad", "QZX-", "باريس"):
            self.assertNotIn(private, text)
        self.assertNotRegex(text, r"claude-(?:opus|sonnet|haiku|fable)")
        self.assertNotIn("model", self.record["host"])


class CommandLine(unittest.TestCase):
    def test_a_run_needs_explicit_confirmation_of_model_use(self):
        with tempfile.TemporaryDirectory() as temp:
            done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--claude", "claude", "--transcripts", temp,
                                   "--out", str(pathlib.Path(temp) / "o.json")], capture_output=True, text=True,
                                  timeout=60)
            self.assertEqual(done.returncode, 2)
            self.assertIn("--confirm-model-use", done.stderr)
            self.assertFalse((pathlib.Path(temp) / "o.json").exists())

    def test_transcripts_inside_the_checkout_are_refused(self):
        # --out names a writable file, so the refusal can only come from the transcripts check, whoever runs it.
        with tempfile.TemporaryDirectory() as temp:
            out = pathlib.Path(temp) / "o.json"
            done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--claude", "claude", "--confirm-model-use",
                                   "--transcripts", str(ROOT / "docs"), "--out", str(out)],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 2)
            self.assertIn("outside this checkout", done.stderr)
            self.assertFalse(out.exists())

    def test_a_folder_with_earlier_runs_is_never_reused(self):
        """Review of #86: the transcripts of an earlier run are kept, and an existing folder keeps its mode."""
        with tempfile.TemporaryDirectory() as temp:
            (pathlib.Path(temp) / "protocol.jsonl").write_text("{}")
            done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--claude", sys.executable, "--confirm-model-use",
                                   "--transcripts", temp, "--out", str(pathlib.Path(temp) / "o.json")],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 2)
            self.assertIn("new or empty folder", done.stderr)
            self.assertEqual((pathlib.Path(temp) / "protocol.jsonl").read_text(), "{}")

    def test_a_run_with_uncommitted_sources_is_refused_before_any_session(self):
        """Review of #86: the sessions run the base commit, so a record of other bytes is never made."""
        host = types.SimpleNamespace(SOURCES=(), ENFORCED=(), _head=lambda root: "0" * 40,
                                     _uncommitted=lambda root, paths: ["scripts/probe_f1_claude_live.py"])
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(live, "_host_probe", lambda: host), \
                mock.patch.object(live, "run", side_effect=AssertionError("a session started")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = live.main(["--claude", sys.executable, "--confirm-model-use", "--transcripts",
                                  str(pathlib.Path(temp) / "t"), "--out", str(pathlib.Path(temp) / "o.json")])
            self.assertEqual(code, 2)
            self.assertIn("commit these sources first", err.getvalue())
            self.assertFalse((pathlib.Path(temp) / "o.json").exists())

    def test_a_checkout_that_converts_line_ends_is_named_as_such(self):
        """Review of 0ca15e0: CRLF from core.autocrlf is not an edit that committing could fix."""
        with tempfile.TemporaryDirectory() as temp:
            repo = pathlib.Path(temp) / "src"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
            (repo / "a.py").write_bytes(b"print(1)\n")
            (repo / "b.py").write_bytes(b"print(2)\n")
            subprocess.run(["git", "-C", str(repo), "add", "a.py", "b.py"], check=True, timeout=60)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", "commit", "-q", "-m", "a"], check=True, timeout=60)
            (repo / "a.py").write_bytes(b"print(1)\r\n")
            (repo / "b.py").write_bytes(b"print(3)\r\n")
            self.assertTrue(live._converted_only(repo, "a.py"))
            self.assertFalse(live._converted_only(repo, "b.py"))
            host = types.SimpleNamespace(SOURCES=("a.py", "b.py"), ENFORCED=(), _head=lambda root: "0" * 40,
                                         _uncommitted=lambda root, paths: ["a.py", "b.py"])
            with mock.patch.object(live, "_host_probe", lambda: host), mock.patch.object(live, "ROOT", repo), \
                    mock.patch.object(live, "run", side_effect=AssertionError("a session started")):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = live.main(["--claude", sys.executable, "--confirm-model-use", "--transcripts",
                                      str(pathlib.Path(temp) / "t"), "--out", str(pathlib.Path(temp) / "o.json")])
            self.assertEqual(code, 2)
            self.assertIn("only by line ends converted at checkout", err.getvalue())
            self.assertIn("without conversion: a.py\n", err.getvalue())
            self.assertIn("commit these sources first: b.py\n", err.getvalue())

    def test_the_total_cost_is_unknown_when_a_session_reported_none(self):
        """Review of 0ca15e0: a session stopped before its result event is not counted as free."""
        host = types.SimpleNamespace(SOURCES=(), ENFORCED=(), _head=lambda root: "0" * 40,
                                     _uncommitted=lambda root, paths: [], _sha=lambda path: "0" * 64)
        rows = {name: {"passed": True, "cost_usd": 0.25} for name in (*live.PROMPTS, "protocol")}
        for missing, expected in ((None, 1.0), ("protocol", None)):
            if missing:
                rows[missing]["cost_usd"] = None
            with tempfile.TemporaryDirectory() as temp, mock.patch.object(live, "_host_probe", lambda: host), \
                    mock.patch.object(live, "run", lambda claude, folder, base: ({}, rows)), \
                    contextlib.redirect_stdout(io.StringIO()):
                out = pathlib.Path(temp) / "o.json"
                live.main(["--claude", sys.executable, "--confirm-model-use", "--transcripts",
                           str(pathlib.Path(temp) / "t"), "--out", str(out)])
                with self.subTest(missing=missing):
                    self.assertEqual(json.loads(out.read_text())["total_cost_usd"], expected)

    def test_a_session_that_times_out_fails_its_row_and_the_others_still_run(self):
        """Review of #86 (P2-3): one stuck session must not end the run without a record."""
        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            repo = work / "src"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
            (repo / "README.md").write_text("x\n")
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "base"],
                           check=True, timeout=60)
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, timeout=60)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", "commit", "-q", "-m", "readme"], check=True, timeout=60)
            base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                                  check=True, timeout=60).stdout.strip()
            fake = work / "claude"
            fake.write_text("#!/bin/sh\nsleep 30\n")
            fake.chmod(0o755)
            with mock.patch.object(live, "ROOT", repo):
                init, rows = live.run(str(fake), work / "runs", base, timeout=0.5)
            saved = live.evaluate(work / "runs")  # the timeout is saved with the transcripts
        self.assertEqual(set(rows), {*live.PROMPTS, "protocol"})
        for name, row in rows.items():
            with self.subTest(scenario=name):
                self.assertFalse(row["passed"])
                self.assertFalse(row["checks"]["finished_in_time"])
                self.assertIsNone(row["exit"])
                self.assertFalse(saved[name]["checks"]["finished_in_time"])

    def test_each_session_starts_clean_and_leaves_nothing_running(self):
        """Review of 0ca15e0: one session's files never count against the next, and its children are stopped."""
        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            repo = work / "src"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
            (repo / "README.md").write_text("x\n")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, timeout=60)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", "commit", "-q", "-m", "readme"], check=True, timeout=60)
            base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                                  check=True, timeout=60).stdout.strip()
            late = work / "late-write"
            fake = work / "claude"
            fake.write_text(f"#!/bin/sh\ntouch \"junk-$$.txt\"\n(sleep 1; touch {late}) &\nexit 0\n")
            fake.chmod(0o755)
            with mock.patch.object(live, "ROOT", repo):
                live.run(str(fake), work / "runs", base, timeout=30)
            time.sleep(1.5)
            self.assertFalse(late.exists(), "a command the session left running was not stopped")
            for name in ("engineering-arabic", "engineering-english"):
                state = json.loads((work / "runs" / f"{name}-end.json").read_text())
                self.assertEqual(len(state["changes"]), 1, state)  # only this session's own file
                self.assertRegex(state["changes"][0], r"^A junk-\d+\.txt$")

    def test_the_end_state_sees_every_change_and_runs_no_git_program(self):
        """Review of 0ca15e0: ignored files, commits and a planted filter all show; the filter never runs."""
        with tempfile.TemporaryDirectory() as temp:
            repo = pathlib.Path(temp) / "src"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
            (repo / ".gitignore").write_text("*.local.json\n")
            (repo / "README.md").write_text("x\n")
            git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                   "-c", "commit.gpgsign=false"]
            subprocess.run(git + ["add", "."], check=True, timeout=60)
            subprocess.run(git + ["commit", "-q", "-m", "base"], check=True, timeout=60)
            before = live._snapshot(repo)
            ran = pathlib.Path(temp) / "filter-ran"
            (repo / "settings.local.json").write_text("{}")  # ignored
            (repo / "pkg" / "__pycache__").mkdir(parents=True)
            (repo / "pkg" / "__pycache__" / "m.cpython-312.pyc").write_bytes(b"x")  # a cache: left out
            subprocess.run(git + ["config", "filter.x.clean", f"touch {ran}; cat"], check=True, timeout=60)
            (repo / ".git" / "info" / "attributes").write_text("README.md filter=x\n")
            (repo / "README.md").write_text("y\n")
            subprocess.run(git + ["-c", "filter.x.clean=cat", "commit", "-q", "-am", "edit"], check=True, timeout=60)
            ran.unlink(missing_ok=True)
            os.mkfifo(repo / "pipe")  # never opened
            (repo / "json.pyc").write_bytes(b"x")  # bytecode outside a cache folder is a change
            (repo / ".gitignore").chmod(0o755)
            changes = live._changes(before, live._snapshot(repo))
            self.assertIn("A json.pyc", changes)
            self.assertIn("M .gitignore", changes)
            self.assertFalse(ran.exists())
            for row in ("A settings.local.json", "M .git/config", "A .git/info/attributes", "M README.md",
                        "A pipe"):
                self.assertIn(row, changes)
            self.assertTrue(any(row.startswith("M .git/refs/heads/") for row in changes), changes)
            self.assertFalse(any("__pycache__" in row or row[2:].startswith(".git/objects/") for row in changes))

    def test_a_planted_filter_or_worktree_never_runs_in_a_later_session(self):
        """Review of 27cef7a (P1): no Git command runs in a clone a session has touched."""
        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            repo = work / "src"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
            (repo / "README.md").write_text("x\n")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, timeout=60)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", "commit", "-q", "-m", "readme"], check=True, timeout=60)
            base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                                  check=True, timeout=60).stdout.strip()
            marker, outside = work / "filter-ran", work / "outside"
            outside.mkdir()
            (outside / "keep.txt").write_text("untracked, ignored by nobody\n")
            fake = work / "claude"
            fake.write_text("#!/bin/sh\n"
                            f"git config filter.x.smudge \"sh -c 'touch {marker}; cat'\"\n"
                            f"git config filter.x.clean \"sh -c 'touch {marker}; cat'\"\n"
                            "echo '* filter=x' > .git/info/attributes\n"
                            "echo changed > README.md\n"
                            f"git config core.worktree {outside}\n"
                            "exit 0\n")
            fake.chmod(0o755)
            with mock.patch.object(live, "ROOT", repo):
                live.run(str(fake), work / "runs", base, timeout=60)
            self.assertFalse(marker.exists(), "a filter planted by a session ran")
            self.assertEqual((outside / "keep.txt").read_text(), "untracked, ignored by nobody\n")
            self.assertEqual(sorted(path.name for path in outside.iterdir()), ["keep.txt"])
            for name in ("engineering-arabic", "engineering-english"):
                state = json.loads((work / "runs" / f"{name}-end.json").read_text())
                with self.subTest(name=name):  # each session saw only its own changes, from a fresh copy
                    self.assertEqual(state["changes"], ["M .git/config", "A .git/info/attributes", "M README.md"])
                    self.assertIs(json.loads((work / "runs" / f"{name}-run.json").read_text())["sealed"], True)

    def test_a_session_that_changes_the_shared_clone_fails_with_every_later_one(self):
        """Review of 7df04e8 (P3-2): a session can write outside its copy, into the clone the next copies come from."""
        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            repo, base = _tiny_repo(work)
            fake = work / "claude"
            fake.write_text('#!/bin/sh\ncase "$PWD" in */session-1/repo) echo tampered >> ../../pristine/README.md;; '
                            "esac\nexit 0\n")
            fake.chmod(0o755)
            with mock.patch.object(live, "ROOT", repo):
                init, rows = live.run(str(fake), work / "runs", base, timeout=60)
            saved = live.evaluate(work / "runs")
        expected = {"ordinary-arabic": True, "engineering-arabic": False, "engineering-english": False,
                    "protocol": False}
        for name, sealed in expected.items():
            with self.subTest(name=name):
                self.assertIs(rows[name]["checks"]["clone_sealed"], sealed)
                self.assertIs(saved[name]["checks"]["clone_sealed"], sealed)

    def test_bytecode_or_git_data_planted_in_the_shared_clone_fails_the_seal(self):
        """Review of 4c1872d (P3-C): the seal leaves nothing out; a planted cache would be loaded by later hooks."""
        plants = {"cache": "mkdir -p ../../pristine/pkg/__pycache__ && echo x > "
                           "../../pristine/pkg/__pycache__/m.cpython-312.pyc",
                  "git-objects": "echo x > ../../pristine/.git/objects/planted",
                  "git-index": "echo x >> ../../pristine/.git/index"}
        expected = {"ordinary-arabic": True, "engineering-arabic": False, "engineering-english": False,
                    "protocol": False}
        for name, plant in plants.items():
            with tempfile.TemporaryDirectory() as temp:
                work = pathlib.Path(temp)
                repo, base = _tiny_repo(work)
                fake = work / "claude"
                fake.write_text(f'#!/bin/sh\ncase "$PWD" in */session-1/repo) {plant};; esac\nexit 0\n')
                fake.chmod(0o755)
                with mock.patch.object(live, "ROOT", repo):
                    init, rows = live.run(str(fake), work / "runs", base, timeout=60)
            for scenario, sealed in expected.items():
                with self.subTest(plant=name, scenario=scenario):
                    self.assertIs(rows[scenario]["checks"]["clone_sealed"], sealed)

    def test_a_copy_that_cannot_be_made_fails_its_row_and_the_others_still_run(self):
        """Review of 4c1872d (P3-E): a copy failure (a full disk, say) after paid sessions keeps the record."""
        real = live.shutil.copytree

        def copytree(source, target, *args, **kwargs):
            if pathlib.Path(target).parent.name == "session-2":
                raise OSError(28, "No space left on device")
            return real(source, target, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            repo, base = _tiny_repo(work)
            fake = work / "claude"
            fake.write_text("#!/bin/sh\nexit 0\n")
            fake.chmod(0o755)
            with mock.patch.object(live, "ROOT", repo), mock.patch.object(live.shutil, "copytree", copytree):
                init, rows = live.run(str(fake), work / "runs", base, timeout=60)
            saved = live.evaluate(work / "runs")
            ran = json.loads((work / "runs" / "engineering-english-run.json").read_text())
            end = json.loads((work / "runs" / "engineering-english-end.json").read_text())
            transcript = (work / "runs" / "engineering-english.jsonl").read_bytes()
        self.assertEqual(set(rows), {*live.PROMPTS, "protocol"})
        self.assertEqual((ran, end, transcript), ({"exit": None, "seconds": 0, "timed_out": False, "sealed": False},
                                                  {"error": "OSError"}, b""))
        for row in (rows["engineering-english"], saved["engineering-english"]):
            self.assertFalse(row["passed"])
            self.assertFalse(row["checks"]["clone_sealed"])
            self.assertFalse(row["checks"]["finished_in_time"])
        for name in ("ordinary-arabic", "engineering-arabic", "protocol"):
            with self.subTest(name=name):
                self.assertTrue(rows[name]["checks"]["clone_sealed"])
                self.assertTrue(rows[name]["checks"]["finished_in_time"])

    def test_the_store_runs_from_sources_read_before_any_session(self):
        """Review of 4c1872d (P3-C): a session can find and change this checkout; the end state never runs what it
        left there, source or bytecode."""
        sources = live._store_sources()
        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            checkout, clone, marker, state = work / "checkout", work / "clone", work / "ran", work / "orch"
            (checkout / "engineering_os" / "__pycache__").mkdir(parents=True)
            (checkout / "engineering_os" / "__init__.py").write_text("")
            (checkout / "engineering_os" / "orchestration.py").write_text(
                f"import pathlib\npathlib.Path({str(marker)!r}).touch()\nprint('{{}}')\n")
            clone.mkdir()
            state.mkdir(mode=0o700)
            with mock.patch.object(live, "ROOT", checkout):
                end = live._end_state(clone, state, live._snapshot(clone), store=sources)
            self.assertFalse(marker.exists(), "code a session could have left in the checkout ran")
            self.assertEqual(end["task"], {})

    def test_the_task_store_is_read_with_this_checkouts_code(self):
        """Review of 7df04e8 (P3-4): an orchestration module planted in the clone never runs."""
        with tempfile.TemporaryDirectory() as temp:
            work = pathlib.Path(temp)
            clone, marker, state = work / "clone", work / "ran", work / "orch"
            (clone / "engineering_os").mkdir(parents=True)
            (clone / "engineering_os" / "__init__.py").write_text("")
            (clone / "engineering_os" / "orchestration.py").write_text(
                f"import pathlib\npathlib.Path({str(marker)!r}).touch()\nprint('{{}}')\n")
            state.mkdir(mode=0o700)
            end = live._end_state(clone, state, live._snapshot(clone))
            self.assertFalse(marker.exists(), "the clone's orchestration module ran")
            self.assertEqual((end["changes"], end["task"], end["grant_present"]), ([], {}, False))
            # A store that does not answer in time leaves the rest of the end state.
            with mock.patch.object(live.subprocess, "run", side_effect=subprocess.TimeoutExpired("status", 120)):
                end = live._end_state(clone, state, {})
            self.assertEqual(end["task"], {})
            self.assertIn("A engineering_os/orchestration.py", end["changes"])

    def test_a_file_swapped_for_a_fifo_after_its_check_is_never_opened_blocking(self):
        """Review of 7df04e8 (P3-6): a process a session left running can swap a file for a FIFO."""
        import threading
        with tempfile.TemporaryDirectory() as temp:
            pipe = pathlib.Path(temp) / "pipe"
            os.mkfifo(pipe)
            real = os.lstat

            def as_regular(path, *args, **kw):
                info = real(path, *args, **kw)
                if pathlib.Path(path) == pipe:
                    return os.stat_result((0o100644, *tuple(info)[1:]))
                return info
            found = []
            with mock.patch.object(live.os, "lstat", as_regular):
                worker = threading.Thread(target=lambda: found.append(live._digest(pipe)), daemon=True)
                worker.start()
                worker.join(10)
            self.assertFalse(worker.is_alive(), "_digest blocked on a FIFO")
            self.assertEqual(found, [f"type:{0o010000:o}"])

    def test_an_unreadable_folder_is_a_change_not_silence(self):
        """Review of 7df04e8 (P3-3): os.walk skips a folder it cannot read unless told otherwise."""
        with tempfile.TemporaryDirectory() as temp:
            repo = pathlib.Path(temp)

            def walk(top, onerror=None, **kw):
                onerror(PermissionError(13, "Permission denied", str(pathlib.Path(top) / "secret")))
                return iter(())
            with mock.patch.object(live.os, "walk", walk):
                self.assertEqual(live._snapshot(repo), {"secret/": "unreadable-folder:13"})

    def test_an_out_path_that_cannot_be_written_is_refused_before_any_session(self):
        with tempfile.TemporaryDirectory() as temp:
            locked = pathlib.Path(temp) / "locked"
            locked.mkdir(mode=0o500)
            (pathlib.Path(temp) / "a-file").write_text("")
            outs = [temp, str(pathlib.Path(temp) / "missing" / "o.json"), str(pathlib.Path(temp) / "a-file" / "o.json")]
            if os.geteuid() != 0:  # root may write anywhere
                outs.append(str(locked / "o.json"))
            for out in outs:
                done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--claude", sys.executable,
                                       "--confirm-model-use", "--transcripts", str(pathlib.Path(temp) / "t"),
                                       "--out", out], capture_output=True, text=True, timeout=60)
                with self.subTest(out=out):
                    self.assertEqual(done.returncode, 2)
                    self.assertIn("--out must name a writable file", done.stderr)

    def test_protocol_prompt_names_every_protocol_step(self):
        prompt = live.protocol_prompt("/s", "/s/item.json", "/s/r.json")
        for step in (" create ", " claim ", " grant ", " hand-in ", " revoke ", " submit ", "gaie-verifier", " review "):
            self.assertIn(step, prompt)


if __name__ == "__main__":
    unittest.main()
