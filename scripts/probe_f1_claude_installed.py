#!/usr/bin/env python3
"""Live check that F1 automatic mode loads after the local install, with no `--settings` flag.

`probe_f1_claude_live.py` passes `--settings .claude/f1-automatic/settings.json` to every session. This
probe answers the remaining question: after `scripts/install_f1_claude_auto.py` has written
`.claude/settings.local.json`, does a new Claude Code session in that checkout load F1 by itself and use
the shortlisted skill?

It clones the committed HEAD into a private folder, confirms that no settings file there or at user level
carries an F1 hook, and first runs a control session with the same command line: before the install it
must receive no F1 context. Then it runs the installer and starts two fresh `claude -p` sessions (one
Arabic and one English read-only engineering request) with no `--settings` argument, and removes the
install.

A skill counts as used only by what the session did, never by the note alone: the main session's first
tool call must be the Skill tool for a shortlisted skill, or a Read or a shell print of its SKILL.md, and
that call's result must not be an error; for a Read or a shell print the result must also show the
skill's own `name:` line.

A run needs `--confirm-model-use`. The record keeps checks, public names and digests only.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import probe_f1_claude_live as live  # noqa: E402 - the shared transcript reader and checks

ROOT = live.ROOT
SCHEMA = "gaie.f1.claude-installed.v1"
SCENARIOS = ("engineering-arabic", "engineering-english")
CONTROL = "ordinary-arabic"  # asked before the install: the same command line must bring no F1 context
LOCAL = ".claude/settings.local.json"
INSTALLER = "scripts/install_f1_claude_auto.py"
SOURCES = (f"{live.MODE}/settings.json", f"{live.MODE}/hook.py", f"{live.MODE}/fallback.py",
           f"{live.MODE}/tool-map.json", INSTALLER, "scripts/probe_f1_claude_live.py",
           "scripts/probe_f1_claude_installed.py")
# The exact check names of a record. A verdict needs every one of them, no other, each exactly True.
CONTROL_CHECKS = ("session_completed", "finished_in_time", "no_f1_start_context", "no_f1_prompt_note")
SCENARIO_CHECKS = ("session_completed", "f1_start_context", "agents_discovered", "router_skill_discovered",
                   "f1_shortlist_injected", "main_session_wrote_nothing", "repository_unchanged", "answer_language",
                   "first_tool_used_shortlisted_skill", "finished_in_time")
INSTALL_TRUE = ("no_f1_hook_before", "local_settings_equal_committed", "work_tree_clean_after_install",
                "local_settings_absent_after_remove")
PRINTERS = {"cat", "head", "sed", "less", "more"}
GIT = ("git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")


def session_argv(claude, name):
    """The live probe's command line without `--settings`: the session must find F1 by itself."""
    return [claude, "-p", live.PROMPTS[name], "--output-format", "stream-json", "--verbose",
            "--include-hook-events", "--no-session-persistence", "--permission-mode", "bypassPermissions",
            "--max-turns", live.TURNS[name], "--max-budget-usd", live.BUDGET[name]]


def f1_hooks(path):
    """Hook commands in one settings file that name the F1 gate; None when the file is absent."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return ["unreadable"]
    found = []
    for entries in (data.get("hooks") or {}).values() if isinstance(data, dict) else ():
        for entry in entries if isinstance(entries, list) else ():
            for hook in (entry.get("hooks") or []) if isinstance(entry, dict) else ():
                command = hook.get("command") if isinstance(hook, dict) else None
                if isinstance(command, str) and "f1-automatic" in command:
                    found.append(command)
    return found


def _first_call(path):
    """The main session's first tool call and its result: (name, input, is_error, result text)."""
    call, result = None, None
    for event in live._events(path):
        if not isinstance(event, dict) or event.get("parent_tool_use_id"):
            continue
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            if call is None and block.get("type") == "tool_use":
                call = block
            elif call is not None and block.get("type") == "tool_result" \
                    and block.get("tool_use_id") == call.get("id"):
                text = block.get("content")
                if isinstance(text, list):
                    text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
                result = (bool(block.get("is_error")), text if isinstance(text, str) else "")
                break
        if result is not None:
            break
    if call is None:
        return None
    data = call.get("input") if isinstance(call.get("input"), dict) else {}
    return call.get("name"), data, (result or (True, ""))[0], (result or (True, ""))[1]


def _printed_skill(command):
    """The skill id whose SKILL.md the first simple command of a shell line prints, else None."""
    try:
        lexer = shlex.shlex(command.split("\n", 1)[0], posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = []
        for word in lexer:
            if set(word) <= set(";&|<>()"):
                break
            words.append(word)
    except ValueError:
        return None
    if not words or words[0] not in PRINTERS:
        return None
    for word in words[1:]:
        match = re.fullmatch(r"(?:\./)?skills/([a-z0-9-]+)/SKILL\.md", word)
        if match:
            return match.group(1)
    return None


def skill_use(path, shortlist, cwd):
    """How the first tool call used a shortlisted skill: {"skill", "route"} or None."""
    first = _first_call(path)
    if first is None:
        return None
    name, data, is_error, text = first
    if is_error:
        return None
    skill, route = None, None
    if name == "Skill" and isinstance(data.get("skill"), str):
        skill, route = data["skill"], "skill-tool"
    elif name == "Read" and isinstance(data.get("file_path"), str):
        inside = live._in_clone(data["file_path"], cwd)
        match = re.fullmatch(r"skills/([a-z0-9-]+)/SKILL\.md", inside or "")
        skill, route = (match.group(1), "read") if match else (None, None)
    elif name == "Bash" and isinstance(data.get("command"), str):
        skill, route = _printed_skill(data["command"]), "shell-print"
    if not skill or skill not in shortlist:
        return None
    if route != "skill-tool" and not re.search(rf"^\s*(?:\d+\s*[→|:\t]\s*)?name:\s*{re.escape(skill)}\s*$", text,
                                               re.MULTILINE):
        return None
    return {"skill": skill, "route": route}


def judge(name, path, after, run_info):
    summary = live.summarize(live._events(path))
    checks = live.check(name, summary, after)
    strict = checks.pop("first_tool_opens_shortlisted_skill", False)
    shortlist = live._shortlisted(summary.get("prompt_context") or "")
    used = skill_use(path, shortlist, summary.get("cwd") or "")
    checks["first_tool_used_shortlisted_skill"] = used is not None
    checks["finished_in_time"] = run_info.get("exit") is not None
    row = live._row(name, path, summary, checks, run_info.get("seconds"), run_info.get("exit"))
    row["prompt_sha256"] = live._sha_text(live.PROMPTS[name])
    row["skill_used"] = used
    row["live_probe_first_tool_check"] = bool(strict)  # the stricter text-only pattern, for comparison
    return row


def control(path, run_info):
    """The session before the install: it must end normally and carry no F1 start context or note."""
    summary = live.summarize(live._events(path))
    row = {"prompt_sha256": live._sha_text(live.PROMPTS[CONTROL]), "exit": run_info.get("exit"),
           "seconds": run_info.get("seconds"),
           "transcript_sha256": hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest(),
           "f1_start_context_bytes": len(summary["start_context"].encode()),
           "f1_prompt_context_bytes": len(summary["prompt_context"].encode()),
           "cost_usd": summary["result"].get("cost_usd")}
    row["checks"] = {"session_completed": bool(live.check(CONTROL, summary).get("session_completed")),
                     "finished_in_time": run_info.get("exit") is not None,
                     "no_f1_start_context": row["f1_start_context_bytes"] == 0,
                     "no_f1_prompt_note": row["f1_prompt_context_bytes"] == 0}
    row["passed"] = all(row["checks"].values())
    return row


def all_true(checks, names):
    """True only for a dict with exactly these keys, each the value True itself (not 1, "true" or [True])."""
    return (isinstance(checks, dict) and set(checks) == set(names) and len(checks) == len(names)
            and all(checks[name] is True for name in names))


def _is_int(value, expected):
    return type(value) is int and value == expected


def passed(record):
    """The verdict, from the recorded facts only; the record test recomputes it.

    Nothing is taken on trust: a missing block, a missing or extra check, or a value that is merely
    truthy fails. An empty `checks` object fails, where `all()` alone would have passed it.
    """
    if not isinstance(record, dict):
        return False
    install, control_row = record.get("install"), record.get("control_before_install")
    sources, rows = record.get("sources"), record.get("scenarios")
    if not (isinstance(install, dict) and isinstance(control_row, dict) and isinstance(sources, dict)
            and isinstance(rows, dict)):
        return False
    digest = sources.get(f"{live.MODE}/settings.json")
    if not (all(install.get(name) is True for name in INSTALL_TRUE)
            and install.get("check_before") == "not-enabled"
            and _is_int(install.get("install_exit"), 0) and _is_int(install.get("remove_exit"), 0)
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
            and install.get("local_settings_sha256") == digest):
        return False
    if not (all_true(control_row.get("checks"), CONTROL_CHECKS)
            and _is_int(control_row.get("f1_start_context_bytes"), 0)
            and _is_int(control_row.get("f1_prompt_context_bytes"), 0)):
        return False
    if set(rows) != set(SCENARIOS):
        return False
    for row in rows.values():
        if not (isinstance(row, dict) and all_true(row.get("checks"), SCENARIO_CHECKS)):
            return False
        used, shortlist = row.get("skill_used"), row.get("shortlist")
        if not (isinstance(used, dict) and isinstance(shortlist, list) and isinstance(used.get("skill"), str)
                and used["skill"] in shortlist and used.get("route") in ("skill-tool", "read", "shell-print")):
            return False
    return True


def _saved(path):
    try:
        value = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def reevaluate(folder, record):
    """Judge a run's saved transcripts again with this file's checks; no model, no install.

    The record's `base_revision` and `sources` stay those of the run. What this adds says which
    verifier judged it again: the digest of this file, and whether the saved transcripts are the
    recorded ones and give the recorded checks and skill.
    """
    folder = pathlib.Path(folder)
    rows = record.get("scenarios") if isinstance(record.get("scenarios"), dict) else {}
    again = {"control_before_install": control(folder / "control.jsonl", _saved(folder / "control-run.json"))}
    for name in SCENARIOS:
        again[name] = judge(name, folder / f"{name}.jsonl", _saved(folder / f"{name}-end.json"),
                            _saved(folder / f"{name}-run.json"))
    recorded = {"control_before_install": record.get("control_before_install"),
                **{name: rows.get(name) for name in SCENARIOS}}
    same = {name: {key: isinstance(recorded[name], dict) and recorded[name].get(key) == row.get(key)
                   for key in ("transcript_sha256", "checks", *(("skill_used",) if name in SCENARIOS else ()))}
            for name, row in again.items()}
    result = {
        "verifier_sha256": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
        "run_revision": record.get("base_revision"),
        "run_probe_sha256": (record.get("sources") or {}).get("scripts/probe_f1_claude_installed.py"),
        "evaluated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model_called": False,
        "same_transcripts": all(row["transcript_sha256"] for row in same.values()),
        "same_checks": all(row["checks"] for row in same.values()),
        "same_skill_used": all(same[name]["skill_used"] for name in SCENARIOS),
        "note": "The run was made by the probe at run_probe_sha256 (commit run_revision). The verdict rules "
                "at verifier_sha256 are later; they judged the saved transcripts and the recorded facts, and "
                "ran no session.",
    }
    result["passed"] = bool(result["same_transcripts"] and result["same_checks"] and result["same_skill_used"]
                            and passed(record))
    return result


def _timed(argv, repo, path, timeout):
    started = time.perf_counter()
    with path.open("wb") as out:
        exit_code = live._session(argv, repo, out, timeout)
    return {"exit": exit_code, "seconds": round(time.perf_counter() - started, 1)}


def _git(repo, *args):
    return subprocess.run([*GIT, "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def run(claude, folder, base, *, timeout=600):
    folder = pathlib.Path(folder)
    record = {"schema": SCHEMA,
              "command": "python3 scripts/probe_f1_claude_installed.py --claude <claude> --transcripts "
                         "<private folder> --out docs/evidence/f1-claude-installed.json --confirm-model-use",
              "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "base_revision": base,
              "sources": {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in SOURCES}}
    with tempfile.TemporaryDirectory(prefix="f1-installed-") as work:
        repo = pathlib.Path(work) / "repo"
        # --no-local: a plain local clone of a shallow checkout copies the objects but drops the shallow
        # boundary, and the installer's history search then fails, so it refuses to remove its own copy.
        subprocess.run([*GIT, "clone", "-q", "--no-local", str(ROOT), str(repo)], check=True)
        subprocess.run([*GIT, "-C", str(repo), "checkout", "-q", "--detach", base], check=True)
        home = pathlib.Path(os.path.expanduser("~"))
        before = {"project": f1_hooks(repo / ".claude/settings.json"), "local": f1_hooks(repo / LOCAL),
                  "user": f1_hooks(home / ".claude/settings.json"),
                  "user_local": f1_hooks(home / ".claude/settings.local.json"),
                  "managed": f1_hooks("/etc/claude-code/managed-settings.json")}
        check = subprocess.run([sys.executable, "-I", "-B", INSTALLER, "--check"], cwd=repo, capture_output=True,
                               text=True)
        info = _timed(session_argv(claude, CONTROL), repo, folder / "control.jsonl", timeout)
        (folder / "control-run.json").write_text(json.dumps(info), encoding="utf-8")
        record["control_before_install"] = control(folder / "control.jsonl", info)
        install = subprocess.run([sys.executable, "-I", "-B", INSTALLER], cwd=repo, capture_output=True, text=True)
        local = repo / LOCAL
        installed = local.is_file() and local.read_bytes() == (repo / live.MODE / "settings.json").read_bytes()
        record["host"] = {"claude_code": subprocess.run([claude, "--version"], capture_output=True,
                                                         text=True).stdout.strip(),
                          "settings_argument": "none", "settings_expected_from": LOCAL,
                          "permission_mode": "bypassPermissions",
                          "claude_config_dir_set": bool(os.environ.get("CLAUDE_CONFIG_DIR")),
                          "session": "a fresh `claude -p` session per scenario, all in one clone"}
        record["install"] = {
            "f1_hooks_before": {key: (None if value is None else len(value)) for key, value in before.items()},
            "no_f1_hook_before": all(not value for value in before.values()),
            "check_before": check.stdout.strip(), "install_exit": install.returncode,
            "install_state": install.stdout.strip(),
            "local_settings_equal_committed": installed,
            "local_settings_sha256": hashlib.sha256(local.read_bytes()).hexdigest() if local.is_file() else None,
            "work_tree_clean_after_install": _git(repo, "status", "--porcelain") == ""}
        rows = {}
        for name in SCENARIOS:
            argv = session_argv(claude, name)
            path = folder / f"{name}.jsonl"
            snapshot = live._snapshot(repo)
            info = _timed(argv, repo, path, timeout)
            try:
                after = {"changes": live._changes(snapshot, live._snapshot(repo))}
            except Exception as exc:  # noqa: BLE001 - a paid run keeps its record; this row fails
                after = {"error": type(exc).__name__}
            (folder / f"{name}-run.json").write_text(json.dumps(info), encoding="utf-8")
            (folder / f"{name}-end.json").write_text(json.dumps(after, indent=2), encoding="utf-8")
            rows[name] = judge(name, path, after, info)
        removal = subprocess.run([sys.executable, "-I", "-B", INSTALLER, "--remove"], cwd=repo, capture_output=True,
                                 text=True)
        record["install"]["remove_exit"] = removal.returncode
        record["install"]["local_settings_absent_after_remove"] = not local.exists()
    record["scenarios"] = rows
    costs = [row.get("cost_usd") for row in (*rows.values(), record["control_before_install"])]
    record["total_cost_usd"] = round(sum(costs), 4) if all(isinstance(c, (int, float)) for c in costs) else None
    record["passed"] = passed(record)
    record["not_proven"] = [
        "That a cloud session runs the installer by itself: this probe ran it.",
        "More than one run: each session ran once, and all three shared one clone.",
        "That no other source could add F1 hooks: five settings files were read for a hook command naming "
        "f1-automatic; the control session before the install is the direct evidence.",
        "Isolation from this host account's own instructions, plugins and MCP servers, which were loaded.",
        "Other models, other prompts, or the interactive (non `-p`) client and its folder-trust prompt.",
        "That the model followed the skill's text: only that its first tool call loaded or printed it.",
        "Isolation from environment variables or command-line defaults of this host other than the settings "
        "files listed under install.f1_hooks_before.",
        "The specialist protocol without --settings; probe_f1_claude_live.py covers it with --settings.",
        "Codex."]
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] + " It uses model quota.")
    parser.add_argument("--claude")
    parser.add_argument("--transcripts", help="private folder for transcripts, outside Git")
    parser.add_argument("--out")
    parser.add_argument("--confirm-model-use", action="store_true",
                        help="required for a run: three live sessions use model quota")
    parser.add_argument("--evaluate", metavar="FOLDER",
                        help="judge a run's saved transcripts again and add the result to --out; no model")
    args = parser.parse_args(argv)
    if args.evaluate:
        if not args.out:
            parser.error("--evaluate needs --out, the record of that run")
        record = json.loads(pathlib.Path(args.out).read_text(encoding="utf-8"))
        record["reevaluation"] = reevaluate(args.evaluate, record)
        pathlib.Path(args.out).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(record["reevaluation"]))
        return 0 if record["reevaluation"]["passed"] else 1
    if not (args.claude and args.transcripts and args.out):
        parser.error("--claude, --transcripts and --out are required")
    if not args.confirm_model_use:
        parser.error("a run uses model quota: pass --confirm-model-use")
    folder = pathlib.Path(args.transcripts).resolve()
    if folder == ROOT or ROOT in folder.parents:
        parser.error("--transcripts must be outside the checkout")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(folder.iterdir()):
        parser.error("--transcripts must be an empty folder")
    os.chmod(folder, 0o700)  # transcripts hold the full stream: the owner alone reads them, whatever the umask
    dirty = _git(ROOT, "status", "--porcelain", "--", *SOURCES)
    if dirty:
        parser.error("commit the sources first: " + dirty.replace("\n", "; "))
    with open(args.out, "a", encoding="utf-8"):  # refuse an unwritable --out before any paid session
        pass
    record = run(args.claude, folder, _git(ROOT, "rev-parse", "HEAD"))
    pathlib.Path(args.out).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({name: {"passed": row["passed"], "skill_used": row["skill_used"]}
                      for name, row in record["scenarios"].items()}
                     | {"control_before_install": record["control_before_install"]["passed"],
                        "passed": record["passed"]}))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
