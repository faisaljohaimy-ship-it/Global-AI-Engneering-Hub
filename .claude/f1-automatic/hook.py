"""F1 automatic mode for Claude Code sessions.

Claude Code loads this file only through .claude/f1-automatic/settings.json: passed
with --settings, or copied by an environment setup script into the untracked
.claude/settings.local.json. The default configuration does not change.

start  (SessionStart) and prompt (UserPromptSubmit), main session only:
       1. The shared engine engineering_os.automatic_hooks, which Codex also runs,
          returns the route context for owner commands.
       2. Otherwise a local lexical shortlist over the skill catalog
          (governance/policies/skill-fabric.json and each skills/<id>/SKILL.md
          description) names at most three SKILL.md paths. A prompt that matches
          fewer than two catalog terms, such as an ordinary question, gets nothing.
       Neither step makes a model call, opens the network or writes a file. Both are
       advisory: any error prints nothing and exits 0. Output never repeats the prompt.

tool   (PreToolUse):
       main session      no output; the normal permission flow applies.
       gaie-specialist   reads are allowed. Writes are allowed only inside the
                         paths of an active grant, Bash only for an exact granted
                         command, and every other tool is refused. With no grant,
                         every write is refused.
       gaie-verifier     Read, Grep and Glob only.
       any subagent      Context7 tools are refused; Context7 is for the main
                         session only.
       Any error refuses when the event came from a subagent.

grant / revoke / hand-in: the orchestrator's commands for the specialist grant.
       The grant lives in the Git directory, outside the tracked tree, at
       <git-dir>/gaie-f1/gs-grant.json. grant prints the file's SHA-256, and
       hand-in --expect SHA exits 1 when the grant file no longer has that digest,
       when a gate file (GATE_FILES) changed since the grant, or when a path changed
       since the grant lies outside the granted paths.

This is advisory coordination plus a host-enforced tool gate. It is not an OS
sandbox: a granted test command can still write anywhere its process may write,
the grant file included, and hand-in is the check that catches it afterwards.
Git-ignored files other than the gate files are not checked.
"""

import hashlib
import json
import math
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time


MAX_EVENT_BYTES = 128 * 1024
MAX_TOOL_EVENT_BYTES = 32 * 1024 * 1024  # a Write event carries the whole file; larger subagent events are refused
READ_CHUNK = 1024 * 1024
MAX_CONTEXT_BYTES = 4096
MAX_PROMPT_CHARS = 8000
MAX_SKILL_BYTES = 8192
SHORTLIST = 3
MIN_MATCHED_TERMS = 2
ROOT = pathlib.Path(__file__).resolve().parents[2]
GRANT_SCHEMA = "gaie.f1.gs-grant.v1"
SPECIALIST = "gaie-specialist"
VERIFIER = "gaie-verifier"
READ_TOOLS = frozenset({"Read", "Grep", "Glob"})
# Harness tools that only return the agent's own report to the invoking session.
# Refusing them leaves a GAIE agent unable to hand back its result.
REPORT_TOOLS = frozenset({"SubagentHandback", "StructuredOutput"})
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
SAFE_ID = re.compile(r"[a-z][a-z0-9-]{0,79}")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/-]{1,240}")
SHELL_META = re.compile(r"[;&|<>$`\\(){}\[\]*?~!#'\"\n\r\t]")
CONTEXT7 = re.compile(r"context7", re.IGNORECASE)
AGENT_KEY = b'"agent_id"'  # how the gate tells a subagent event it cannot parse
MAX_GRANT_SECONDS = 3600
MAX_GRANT_PATHS = 64
MAX_GRANT_COMMANDS = 16
MAX_COMMAND_WORDS = 32
# Files that decide what the gate does. A granted command could rewrite them, and
# .claude/settings.local.json is git-ignored, so hand-in compares their digests.
GATE_FILES = (".claude/f1-automatic/hook.py", ".claude/f1-automatic/settings.json",
              ".claude/settings.json", ".claude/settings.local.json")
SESSION_NOTE = (
    "F1 automatic mode (Claude Code). Answer an ordinary question directly, with no tool or agent. "
    "Before a gaie-specialist works an item, grant its paths with "
    "`python3 .claude/f1-automatic/hook.py grant --task ID --path P [--command CMD]`; after it returns, "
    "run `python3 .claude/f1-automatic/hook.py hand-in --expect SHA` (the sha256 grant printed) "
    "before gaie-verifier reviews. "
    "Use Context7 only from this main session, never through an agent."
)
SHORTLIST_HEAD = (
    "F1 shortlist from the local skill index (no model call). If this is engineering work, "
    "open only the one SKILL.md that fits before loading anything else; otherwise ignore this note."
)
_STOPWORDS = (
    "a an and are as at be by can could do does for from get give has have how i if in into is it its "
    "let me my need of on or our please should so that the then this to us use using we what when where "
    "which who why will with would you your all any some just also make add new file files code "
    "project projects repo repository here there now want like "
    "في من على الى إلى عن هذا هذه ذلك تلك التي الذي ما ماذا كيف لماذا هل مع او أو ثم كل لي انا أنا "
    "نحن انت أنت هو هي المستودع مستودع المشروع مشروع الملف ملف الكود عند بعد قبل كان يكون اريد أريد "
    "ابغى أبغى ابي أبي لو سمحت رجاء"
)


# --------------------------------------------------------------------- shared helpers

def _engine():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from engineering_os import automatic, automatic_hooks, gaie_router
    return automatic, automatic_hooks, gaie_router


def _read(limit=MAX_EVENT_BYTES):
    return sys.stdin.buffer.read(limit + 1)


def _subagent_marker_in_rest(head, stream=None, chunk=READ_CHUNK):
    """Scan the rest of an oversized event, in bounded pieces, for the subagent key.

    The host may put agent_id after a large tool_input, so the whole event is scanned;
    only a short overlap between pieces is kept in memory.
    """
    stream = stream if stream is not None else sys.stdin.buffer
    if AGENT_KEY in head:
        return True
    tail = head[-len(AGENT_KEY):]
    while True:
        block = stream.read(chunk)
        if not block:
            return False
        window = tail + block
        if AGENT_KEY in window:
            return True
        tail = window[-len(AGENT_KEY):]


def _parse(data, limit=MAX_EVENT_BYTES):
    if len(data) > limit:
        raise ValueError("hook event too large")
    event = json.loads(data)
    if not isinstance(event, dict):
        raise ValueError("hook event must be a JSON object")
    return event


def _emit(event_name, context):
    if not context or len(context.encode("utf-8")) > MAX_CONTEXT_BYTES:
        return
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": context}},
                     ensure_ascii=True))


def _in_scope_workspace(event, automatic):
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return False
    workspace = pathlib.Path(cwd).resolve(strict=True)
    return workspace.is_dir() and (workspace.is_relative_to(ROOT) or automatic.is_registered_checkout(workspace))


# --------------------------------------------------------------------- shortlist index

def _terms(text, router):
    out = set()
    for token in router.normalize(text):
        for form in (token, router._strip(token)):
            if len(form) >= (2 if router._ARABIC.search(form) else 3):
                out.add(form)
    return out


def _description(skill_file):
    try:
        with open(skill_file, "rb") as handle:
            head = handle.read(MAX_SKILL_BYTES).decode("utf-8", "replace")
    except OSError:
        return None
    lines = head.split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("description:"):
            return line[len("description:"):].strip().strip("\"'")
    return None


GLOSSARY = (
    # Arabic engineering words a prompt may use -> catalog terms. It extends the router's own
    # bilingual focus lexicon (governance/policies/gaie-routes.json "focus").
    ("تبعيات|اعتماديات|حزم|مكتبات", "dependency dependencies package packages library libraries"),
    ("سلسله التوريد|سلسله الامداد", "supply chain"),
    ("امني|امنيه|ثغرات|ثغره", "security vulnerability"),
    ("اسرار|مفاتيح سريه", "secrets"),
    ("مراجعه|تدقيق|فحص", "review audit inspect"),
    ("اختبار|اختبارات|فحوصات", "test tests testing"),
    ("متصفح|كروميوم", "browser chromium rendering"),
    ("استعلام|استعلامات", "query queries sql"),
    ("فهرس|فهارس", "index indexes"),
    ("سياق|مخرجات طويله", "context output"),
    ("نشر|اطلاق|اصدار", "release deploy deployment"),
    ("اشتراكات|مستاجرين|منصه", "saas subscription tenant platform"),
    ("ترخيص|رخصه", "license"),
    ("عربي|ثنائي اللغه|يمين لليسار", "bilingual arabic rtl"),
    ("مشهد|مشاهد", "scene scenes"),
    ("ثلاثي الابعاد", "3d"),
    ("نموذج|نماذج|وكيل", "model models agent"),
    ("تكلفه|تكاليف|فوتره", "cost"),
    ("سجلات|مراقبه|قياس", "logs observability metrics"),
    ("توثيق|وثائق", "documentation docs"),
)


def _lexicon(root, router):
    """(alternatives, catalog terms): each alternative is the term set a prompt must contain."""
    groups = []
    try:
        routes = json.loads((root / "governance/policies/gaie-routes.json").read_text(encoding="utf-8"))
        focus = routes.get("focus", {}) if isinstance(routes, dict) else {}
    except (OSError, ValueError):
        focus = {}
    for name, phrases in sorted(focus.items()):
        if not isinstance(phrases, list):
            continue
        arabic = [p for p in phrases if isinstance(p, str) and router._ARABIC.search(p)]
        latin = " ".join([name] + [p for p in phrases if isinstance(p, str) and not router._ARABIC.search(p)])
        groups.append(([_terms(p, router) for p in arabic], _terms(latin, router)))
    for alternatives, latin in GLOSSARY:
        groups.append(([_terms(p, router) for p in alternatives.split("|")], _terms(latin, router)))
    return [(alts, latin) for alts, latin in groups if alts and latin]


def build_index(root, router):
    """Rows of the closed skill catalog that a shortlist may name, with their terms."""
    policy = json.loads((root / "governance/policies/skill-fabric.json").read_text(encoding="utf-8"))
    stop = _terms(_STOPWORDS, router)
    rows = []
    for row in policy.get("skills", []):
        skill_id = row.get("id")
        if (not isinstance(skill_id, str) or not SAFE_ID.fullmatch(skill_id) or row.get("baseline")
                or skill_id.startswith("gaie-")):
            continue  # baseline and gaie-* engines are reached through the router, not the shortlist
        path = f"skills/{skill_id}/SKILL.md"
        description = _description(root / path)
        if description is None:
            continue
        text = " ".join((skill_id.replace("-", " "), description, str(row.get("role", ""))))
        triggers = row.get("triggers")
        groups = None
        if isinstance(triggers, list) and triggers:
            groups = [{form for word in group for form in _terms(str(word), router)} for group in triggers]
        rows.append({"id": skill_id, "path": path, "description": description, "terms": _terms(text, router) - stop,
                     "triggers": groups, "tool": row.get("local_tool") if isinstance(row.get("local_tool"), str) else None})
    return {"rows": rows, "stop": stop, "lexicon": _lexicon(root, router)}


def _units(prompt, index, router):
    """Query units: each prompt term alone, and each lexicon group the prompt names, as one unit."""
    query = _terms(prompt[:MAX_PROMPT_CHARS], router) - index["stop"]
    units = [frozenset({term}) for term in sorted(query)]
    for alternatives, latin in index["lexicon"]:
        if any(alt and alt <= query for alt in alternatives):
            units.append(frozenset(latin))
    return query, units


def shortlist(prompt, index, router, limit=SHORTLIST):
    rows = index["rows"]
    query, units = _units(prompt, index, router)
    if not units or not rows:
        return []
    every = set().union(*units)
    frequency = {}
    for row in rows:
        for term in row["terms"] & every:
            frequency[term] = frequency.get(term, 0) + 1
    average = sum(len(row["terms"]) for row in rows) / len(rows)

    def weight(term, norm):
        seen = frequency.get(term, 0)
        return math.log(1 + (len(rows) - seen + 0.5) / (seen + 0.5)) * 2.2 / (1 + norm)

    scored = []
    for row in rows:
        norm = 1.2 * (0.25 + 0.75 * len(row["terms"]) / average)
        hits = [unit & row["terms"] for unit in units if unit & row["terms"]]
        bonus = 0.0
        if row["triggers"] is not None:
            # On-demand rows keep the #72 rule: every trigger group must match the prompt.
            if not all(group & (query | every) for group in row["triggers"]):
                continue
            hits += [group & (query | every) for group in row["triggers"]]
            bonus = 100.0
        if len(hits) < MIN_MATCHED_TERMS:
            continue
        score = bonus + sum(max(weight(term, norm) for term in hit) for hit in hits)
        scored.append((-round(score, 9), row["id"], row))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [row for _, _, row in scored[:limit]]


def shortlist_context(picks):
    lines = [SHORTLIST_HEAD]
    for number, row in enumerate(picks, 1):
        summary = " ".join(row["description"].split())
        if len(summary) > 110:
            summary = summary[:107].rstrip() + "..."
        tool = f" (local tool {row['tool']})" if row["tool"] and SAFE_PATH.fullmatch(row["tool"]) else ""
        lines.append(f"{number}. {row['path']}{tool}: {summary}")
    return "\n".join(lines)


def prompt_context(event):
    automatic, automatic_hooks, router = _engine()
    shared = automatic_hooks.context_from_event(event, hub_root=ROOT)
    if shared:
        return shared["hookSpecificOutput"]["additionalContext"]
    if event.get("agent_id") is not None or not _in_scope_workspace(event, automatic):
        return None
    prompt = event.get("prompt")
    if not isinstance(prompt, str):
        return None
    picks = shortlist(prompt, build_index(ROOT, router), router)
    return shortlist_context(picks) if picks else None


def start_context(event):
    automatic, automatic_hooks, _ = _engine()
    shared = automatic_hooks.context_from_event(event, hub_root=ROOT)
    if not shared:
        return None
    return shared["hookSpecificOutput"]["additionalContext"] + " " + SESSION_NOTE


# --------------------------------------------------------------------- specialist grant

def _git_dir(root=ROOT):
    marker = root / ".git"
    if marker.is_dir():
        return marker
    text = marker.read_text(encoding="utf-8").strip()
    if not text.startswith("gitdir:"):
        raise ValueError("unreadable .git file")
    target = pathlib.Path(text[len("gitdir:"):].strip())
    return target if target.is_absolute() else (root / target).resolve()


def grant_file(root=ROOT):
    return _git_dir(root) / "gaie-f1" / "gs-grant.json"


def _valid_path(value):
    if not isinstance(value, str) or not SAFE_PATH.fullmatch(value):
        return False
    parts = value.rstrip("/").split("/")
    return (not value.startswith("/") and all(part not in ("", ".", "..") for part in parts)
            and parts[0] != ".git")


def _valid_command(argv):
    # A word with a space can never match: the gate splits the command on spaces and
    # refuses quotes, so such a grant would only look usable.
    return (isinstance(argv, list) and 1 <= len(argv) <= MAX_COMMAND_WORDS
            and all(isinstance(word, str) and word and " " not in word and not SHELL_META.search(word)
                    for word in argv))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_grant(root=ROOT, now=None):
    try:
        grant = json.loads(grant_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(grant, dict) or grant.get("schema") != GRANT_SCHEMA or grant.get("root") != str(root)
            or not _number(grant.get("expires_at")) or not _number(grant.get("created_at"))
            or not 0 < grant["expires_at"] - grant["created_at"] <= MAX_GRANT_SECONDS
            or (now if now is not None else time.time()) >= grant["expires_at"]):
        return None
    paths, commands = grant.get("paths"), grant.get("commands")
    if (not isinstance(paths, list) or not 1 <= len(paths) <= MAX_GRANT_PATHS
            or not all(_valid_path(p) for p in paths) or not isinstance(commands, list)
            or len(commands) > MAX_GRANT_COMMANDS or not all(_valid_command(c) for c in commands)):
        return None
    return grant


def _within(rel, paths):
    return any(rel == p.rstrip("/") or rel.startswith(p.rstrip("/") + "/") for p in paths)


def _relative(target, cwd, root=ROOT):
    path = pathlib.Path(target)
    if not path.is_absolute():
        path = pathlib.Path(cwd) / path
    resolved = pathlib.Path(os.path.realpath(path))
    real_root = pathlib.Path(os.path.realpath(root))
    if not resolved.is_relative_to(real_root):
        return None
    rel = resolved.relative_to(real_root).as_posix()
    return None if rel in ("", ".") or rel.split("/")[0] == ".git" else rel


def _git(root, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
         "-C", str(root), *args],
        env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True).stdout


def _changed(root, head):
    names = set(_git(root, "diff", "--name-only", "--no-renames", "-z", head, "--").decode().split("\0"))
    names |= set(_git(root, "ls-files", "--others", "--exclude-standard", "-z").decode().split("\0"))
    return sorted(name for name in names if name)


def _digest(root, rel):
    try:
        return hashlib.sha256((root / rel).read_bytes()).hexdigest()
    except OSError:
        return None


def grant_bytes(grant):
    return (json.dumps(grant, indent=2, sort_keys=True) + "\n").encode("utf-8")


def write_grant(task, paths, commands, ttl, root=ROOT, now=None):
    """Write the grant and return it. Its file digest is sha256(grant_bytes(grant))."""
    now = now if now is not None else time.time()
    if not isinstance(ttl, int) or isinstance(ttl, bool) or not 60 <= ttl <= MAX_GRANT_SECONDS:
        raise ValueError(f"grant needs a ttl of 60 to {MAX_GRANT_SECONDS} seconds")
    if not SAFE_ID.fullmatch(task or ""):
        raise ValueError("grant needs a safe task id")
    paths = sorted(set(paths or ()))
    try:
        argv = [shlex.split(command) for command in commands]
    except ValueError:
        raise ValueError("grant commands must be plain words") from None
    if (not 1 <= len(paths) <= MAX_GRANT_PATHS or not all(_valid_path(p) for p in paths)
            or len(argv) > MAX_GRANT_COMMANDS or not all(_valid_command(a) for a in argv)):
        raise ValueError(f"grant needs 1 to {MAX_GRANT_PATHS} literal repository paths and at most "
                         f"{MAX_GRANT_COMMANDS} commands of 1 to {MAX_COMMAND_WORDS} plain words")
    head = _git(root, "rev-parse", "--verify", "HEAD").decode().strip()
    grant = {"schema": GRANT_SCHEMA, "task": task, "root": str(root), "paths": paths,
             "commands": argv, "head": head, "baseline": {rel: _digest(root, rel) for rel in _changed(root, head)},
             "gate": {rel: _digest(root, rel) for rel in GATE_FILES},
             "created_at": now, "expires_at": now + ttl}
    target = grant_file(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(grant_bytes(grant))
    os.replace(temporary, target)
    return grant


def hand_in(root=ROOT, expect=None):
    """Check the work done under the grant. With expect, the grant file must still have that digest."""
    try:
        raw = grant_file(root).read_bytes()
    except OSError:
        return {"status": "no-grant", "outside": [], "changed": []}
    digest = hashlib.sha256(raw).hexdigest()
    if expect is not None and digest != expect:
        return {"status": "grant-changed", "grant_sha256": digest, "outside": [], "changed": []}
    try:
        grant = json.loads(raw)
        head, paths, baseline, gate = grant["head"], grant["paths"], grant["baseline"], grant["gate"]
        if not (isinstance(head, str) and isinstance(paths, list) and isinstance(baseline, dict)
                and isinstance(gate, dict) and set(gate) == set(GATE_FILES)):
            raise ValueError("malformed grant")
    except (ValueError, TypeError, KeyError):
        return {"status": "invalid-grant", "grant_sha256": digest, "outside": [], "changed": []}
    changed = []
    for rel in sorted(set(_changed(root, head)) | set(baseline)):
        if rel in baseline and baseline[rel] == _digest(root, rel):
            continue
        changed.append(rel)
    outside = [rel for rel in changed if not _within(rel, paths)]
    gate_changed = [rel for rel in GATE_FILES if gate[rel] != _digest(root, rel)]
    status = "gate-changed" if gate_changed else "out-of-scope" if outside else "in-scope"
    return {"status": status, "task": grant.get("task"), "grant_sha256": digest,
            "changed": changed, "outside": outside, "gate_changed": gate_changed}


# --------------------------------------------------------------------- tool gate

def tool_decision(event, root=ROOT, now=None):
    """Return a refusal reason, or None to leave the call to the normal permission flow."""
    agent_id = event.get("agent_id")
    if agent_id is None:
        return None
    agent_type = event.get("agent_type")
    tool = event.get("tool_name")
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if not isinstance(tool, str):
        return "F1: a subagent tool call without a tool name is refused."
    if CONTEXT7.search(tool):
        return "F1: Context7 is used only from the main Claude session, never through an agent."
    if tool in REPORT_TOOLS:
        return None
    if agent_type == VERIFIER:
        return None if tool in READ_TOOLS else f"F1: gaie-verifier is read-only; {tool} is refused."
    if agent_type != SPECIALIST:
        return None
    if tool in READ_TOOLS:
        return None
    grant = load_grant(root, now)
    if grant is None:
        return "F1: gaie-specialist has no active write grant from the orchestrator; writes are refused."
    if tool in WRITE_TOOLS:
        target = tool_input.get(WRITE_TOOLS[tool])
        cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else str(root)
        rel = _relative(target, cwd, root) if isinstance(target, str) and target else None
        if rel is not None and _within(rel, grant["paths"]):
            return None
        return f"F1: {tool} is outside the paths granted for task {grant['task']}; refused."
    if tool == "Bash":
        command = tool_input.get("command")
        if isinstance(command, str) and not SHELL_META.search(command):
            try:
                if shlex.split(command) in grant["commands"]:
                    return None
            except ValueError:
                pass
        return f"F1: Bash for gaie-specialist runs only a command granted for task {grant['task']}; refused."
    return f"F1: gaie-specialist may not use {tool}."


# --------------------------------------------------------------------- entry points

def _hook(mode):
    if mode == "tool":
        raw = b""
        try:
            raw = _read(MAX_TOOL_EVENT_BYTES)
            if len(raw) > MAX_TOOL_EVENT_BYTES:
                # Too large to parse. A subagent's event is refused; the main session's
                # (a very large Write) keeps the normal permission flow.
                if _subagent_marker_in_rest(raw):
                    sys.stderr.write("F1: the subagent tool event is too large for the gate; refused.\n")
                    return 2
                return 0
            reason = tool_decision(_parse(raw, MAX_TOOL_EVENT_BYTES))
        except Exception:
            if AGENT_KEY in raw or not raw:
                sys.stderr.write("F1: the tool gate failed for a subagent call; refused.\n")
                return 2
            return 0
        if reason:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": reason}}, ensure_ascii=True))
        return 0
    try:
        event = _parse(_read())
        if event.get("hook_event_name") == "SessionStart" and mode == "start":
            _emit("SessionStart", start_context(event))
        elif event.get("hook_event_name") == "UserPromptSubmit" and mode == "prompt":
            _emit("UserPromptSubmit", prompt_context(event))
    except Exception:
        pass  # advisory: a failed read or route leaves the turn usable
    return 0


def main(argv):
    if len(argv) == 1 and argv[0] in ("start", "prompt", "tool"):
        return _hook(argv[0])
    import argparse
    parser = argparse.ArgumentParser(prog="hook.py", description="F1 specialist grant for Claude Code.")
    sub = parser.add_subparsers(dest="action", required=True)
    grant = sub.add_parser("grant")
    grant.add_argument("--task", required=True)
    grant.add_argument("--path", action="append", required=True)
    grant.add_argument("--command", action="append", default=[])
    grant.add_argument("--ttl", type=int, default=3600)
    sub.add_parser("revoke")
    sub.add_parser("hand-in").add_argument("--expect", required=True, metavar="SHA256",
                                           help="the sha256 that grant printed")
    sub.add_parser("shortlist").add_argument("prompt")
    args = parser.parse_args(argv)
    if args.action == "grant":
        try:
            record = write_grant(args.task, args.path, args.command, args.ttl, root=ROOT)
        except ValueError as error:
            parser.error(str(error))
        print(json.dumps({"task": record["task"], "paths": record["paths"], "expires_at": record["expires_at"],
                          "sha256": hashlib.sha256(grant_bytes(record)).hexdigest()}))
        return 0
    if args.action == "revoke":
        try:
            grant_file(ROOT).unlink()
        except FileNotFoundError:
            pass
        return 0
    if args.action == "hand-in":
        result = hand_in(ROOT, args.expect)
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "in-scope" else 1
    _, _, router = _engine()
    picks = shortlist(args.prompt, build_index(ROOT, router), router)
    if picks:
        print(shortlist_context(picks))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
