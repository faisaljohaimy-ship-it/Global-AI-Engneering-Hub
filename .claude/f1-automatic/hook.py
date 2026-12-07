"""F1 automatic mode for Claude Code sessions.

Claude Code loads this file only through .claude/f1-automatic/settings.json: passed
with --settings, or copied by an environment setup script into the untracked
.claude/settings.local.json. The default configuration does not change.

start  (SessionStart) and prompt (UserPromptSubmit), main session only:
       1. The shared engine engineering_os.automatic_hooks, which Codex also runs,
          returns the route context for owner commands.
       2. Otherwise a local lexical shortlist over the skill catalog
          (governance/policies/skill-fabric.json and each skills/<id>/SKILL.md
          description) names at most three SKILL.md paths. A prompt must match at
          least two catalog terms that are not everyday words, so an ordinary question
          gets nothing.
       Neither step makes a model call, opens the network or writes a file. Both are
       advisory: any error prints nothing and exits 0, and settings.json adds
       `|| exit 0` so even a hook.py that cannot load never blocks a prompt. Both
       import the shared engine from this checkout (engineering_os and
       scripts/security_scan.py) through a finder that serves only those two
       packages, from the checkout and nowhere else; the checkout never goes on
       sys.path, and no grant may name those files (IMPORTED, SHADOWED).

tool   (PreToolUse), one policy for Claude Code and Codex tool names (tool-map.json):
       main session      `{}`: no decision, the normal permission flow applies.
       gaie-specialist   reads are allowed. Writes and patches only inside the paths
                         of an active grant, the shell only for an exact granted
                         command, and every other tool is refused. With no grant,
                         every write is refused.
       gaie-verifier     read tools only.
       any subagent      Context7 tools are refused; Context7 is for the main
                         session only.
       A plugin's scoped name ("gaie:gaie-specialist") and Codex's names
       ("gaie_specialist") get the same role. Once loaded, hook.py prints one JSON
       object for every call, `{}` or a deny, and exits 0. settings.json passes that
       object on only when it starts with "{". Anything else (hook.py missing, cut
       short, empty, or exiting non-zero before reading the event) runs fallback.py,
       which refuses events that name "agent_id" and prints "main-session" for the
       others; without that word the call is refused. Whether the host also refuses a
       call when the hook times out (10 s) is not verified. Codex runs this gate only
       where Codex's own hook configuration runs this command; none does yet.

grant / hand-in / revoke: the orchestrator's commands, the same for both engines.
       Run them as `python3 -I -B .claude/f1-automatic/hook.py ...`. grant binds the
       work item to its engineering_os.orchestration lease and stores the grant in
       the Git directory, at <git-dir>/gaie-f1/gs-grant.json, and prints the file's
       SHA-256. hand-in --expect SHA exits 1, and removes the grant, when the grant
       file no longer has that digest, when the Git data it compares against, a
       .gitignore or a gate file (GATE_FILES) changed since the grant, or when a path
       changed since the grant lies outside the granted paths, or when hand-in itself
       fails (hand-in-error). revoke --expect SHA removes the grant and exits 1 when
       the digest differs. The lease is checked when the grant is written; the gate
       does not consult the store afterwards.

hand-in does not trust the index or Git's ignore and filter settings: it hashes every
file of the grant's commit from the working tree itself, lists untracked files
against an empty index with only the .gitignore files, and refuses when the commit's
tree, the repository config or any .gitignore changed since the grant.

What this proves, and what it does not. The tool gate is enforced by the host; it is
not an OS sandbox. A granted command runs with the user's rights. If it runs code the
specialist wrote (a test, a build script), that code can rewrite hook.py, fallback.py
or the tool map, put a module on the import path (an ignored __pycache__/*.pyc that
`python3 -B` still loads), change user or managed settings, or plant other
git-ignored files before hand-in runs, and hand-in then proves nothing about that
item. hand-in checks the state at the moment it runs; git-ignored files other than
the gate files are not checked, nor are changes inside submodules or nested
repositories. A write-only grant cannot change the code hook.py runs: no grant may
name the gate files, the engine it imports or a file that would shadow it.
"""

import contextlib
import hashlib
import json
import math
import os
import pathlib
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time


MAX_EVENT_BYTES = 128 * 1024
MAX_TOOL_EVENT_BYTES = 32 * 1024 * 1024  # a Write event carries the whole file; larger subagent events are refused
MAX_SCAN_BYTES = 256 * 1024 * 1024  # past this an event is refused whoever sent it: the scan must end in time
MAX_DIGEST_BYTES = 64 * 1024 * 1024  # a larger file is never read whole: it counts as changed
TOO_LARGE = "too-large"  # never equal to itself: see _same
READ_CHUNK = 1024 * 1024
MAX_CONTEXT_BYTES = 4096
MAX_PROMPT_CHARS = 8000
MAX_SKILL_BYTES = 8192
MAX_TOOL_MAP_BYTES = 64 * 1024
SHORTLIST = 3
MIN_MATCHED_TERMS = 2
MODE_DIR = pathlib.Path(__file__).resolve().parent
ROOT = MODE_DIR.parents[1]
TOOL_MAP = MODE_DIR / "tool-map.json"
TOOL_MAP_SCHEMA = "gaie.f1.tool-map.v1"
TOOL_CLASSES = {"read": None, "report": None, "write": "field", "patch": "field", "shell": "field"}
ENGINES = frozenset({"claude-code", "codex"})
GRANT_SCHEMA = "gaie.f1.gs-grant.v1"
GRANT_NAME = "gs-grant.json"
SAFE_ID = re.compile(r"[a-z][a-z0-9-]{0,79}")
TASK_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}")  # engineering_os.orchestration task ids
LEASE_ID = re.compile(r"[a-f0-9]{32}")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/-]{1,240}")
SHELL_META = re.compile(r"[;&|<>$`\\(){}\[\]*?~!#'\"\n\r\t]")
PATCH_TARGET = re.compile(r"\*\*\* (?:Add File|Update File|Delete File|Move to): ([^\n]*)")
# Context7 and the names its tools go by; the markers of governance/policies/component-ownership.json.
CONTEXT7 = re.compile(r"context-?7|resolve-library-id|query-docs", re.IGNORECASE)
MCP_RESOURCE_TOOLS = ("ListMcpResourcesTool", "ReadMcpResourceTool", "ReadMcpResourceDirTool")
AGENT_KEY = b'"agent_id"'  # how the gate tells a subagent event it cannot parse
MAX_GRANT_SECONDS = 3600
CLOCK_SKEW_SECONDS = 60
MAX_GRANT_FILE_BYTES = 256 * 1024
MAX_GRANT_PATHS = 64
MAX_GRANT_COMMANDS = 16
MAX_COMMAND_WORDS = 32
# Files that decide what the gate does. A granted command could rewrite them, and
# .claude/settings.local.json is git-ignored, so hand-in compares their digests.
GATE_FILES = (".claude/f1-automatic/hook.py", ".claude/f1-automatic/settings.json",
              ".claude/f1-automatic/fallback.py", ".claude/f1-automatic/tool-map.json",
              ".claude/settings.json", ".claude/settings.local.json")
# The checkout code the hooks import (start, prompt, shortlist, grant --lease). A
# specialist who could write it would run code outside the gate before review.
IMPORTED = ("engineering_os", "scripts/security_scan.py")
CHECKOUT_PACKAGES = ("engineering_os", "scripts")  # the only top-level names imported from the checkout
# A grant path may not be, hold or lie inside any of these.
PROTECTED = GATE_FILES + (".claude/f1-automatic",) + IMPORTED
# Nor may it start with one of these: a file there would be imported instead of, or
# before, the code above (scripts.py over the namespace package, scripts/__init__.py,
# scripts/security_scan/ or .so over security_scan.py, a planted __pycache__ entry).
SHADOWED = ("engineering_os", "scripts.", "scripts/__init__", "scripts/security_scan", "scripts/__pycache__")
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TREE_ENTRY = re.compile(rb"(\d{6}) (\w+) ([0-9a-f]{40}|[0-9a-f]{64}) +(\d+|-)\t(.+)", re.DOTALL)
LEASE_FIELDS = {"task": str, "lease_id": str, "task_version": int, "branch": str, "engine": str, "actor": str,
                "expires_at": (int, float)}
_HOOK = "python3 -I -B .claude/f1-automatic/hook.py"
SESSION_NOTE = (
    "F1 automatic mode (Claude Code). Answer an ordinary question directly, with no tool or agent. "
    "Specialist work follows one protocol for Claude Code and Codex: claim the item's lease with "
    "`python3 -m engineering_os.orchestration`, then "
    f"`{_HOOK} grant --task ID --state-dir DIR --lease LEASE --path P [--command CMD]`. The gate runs only "
    "granted commands word for word, so grant each one the specialist must run (its role check "
    "`python3 -m engineering_os.agent_team role ROLE --json` and its test commands); it cannot commit, so "
    "commit its work yourself after revoke. After the "
    f"gaie-specialist returns, run `{_HOOK} hand-in --expect SHA` (the sha256 grant printed), then "
    f"`{_HOOK} revoke --expect SHA`, then submit the receipts and have gaie-verifier review. "
    "A failed hand-in or revoke ends the grant. One writer at a time: grant refuses while another grant "
    "is active; verifiers may run in parallel. Codex subagents are not gated until Codex's own hook "
    "configuration runs this gate. Use Context7 only from this main session, never through an agent."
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

class _CheckoutFinder:
    """Find the hub's two packages in the checkout, ahead of the standard finders.

    It serves no other name, and the checkout never goes on sys.path, so no other file
    in it can stand in for a module the engine imports, not even an optional one this
    interpreter lacks (_uuid, _ctypes). It goes first so that no other portion on
    sys.path (a site-packages scripts/ folder) takes the place of the checkout's own.
    SHADOWED keeps grants away from the names these two resolve to.
    """

    def __init__(self, root):
        self.root = str(root)

    def find_spec(self, name, path=None, target=None):
        if name not in CHECKOUT_PACKAGES:
            return None
        import importlib.machinery
        return importlib.machinery.PathFinder.find_spec(name, [self.root])


def _import_checkout(root):
    if not any(isinstance(finder, _CheckoutFinder) and finder.root == str(root) for finder in sys.meta_path):
        sys.meta_path.insert(0, _CheckoutFinder(root))


def _engine():
    _import_checkout(ROOT)
    from engineering_os import automatic, automatic_hooks, gaie_router
    return automatic, automatic_hooks, gaie_router


def _router():
    """The router alone: what every prompt needs. The rest of the engine loads on demand."""
    _import_checkout(ROOT)
    from engineering_os import gaie_router
    return gaie_router


def _may_be_command(prompt, router):
    """False only when the shared adapter would certainly ignore the prompt: no command word.

    engineering_os.automatic.classify returns "ignored" (no context) for exactly these
    prompts, so skipping it changes no output and saves importing the rest of the engine.
    """
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > router.MAX_TEXT:
        return False
    try:
        verbs = router.classify(prompt, router.policy())[0]
    except Exception:  # let the shared adapter decide, as before
        return True
    return bool(verbs)


def _read(limit=MAX_EVENT_BYTES):
    return sys.stdin.buffer.read(limit + 1)


def _subagent_marker_in_rest(head, stream=None, chunk=READ_CHUNK, limit=MAX_SCAN_BYTES):
    """Return True when an oversized event must be refused as a subagent's.

    The host may put agent_id after a large tool_input, so the event is scanned up to
    limit bytes in bounded pieces; only a short overlap is kept in memory. An event
    longer than limit is refused without reading the rest.
    """
    stream = stream if stream is not None else sys.stdin.buffer
    if AGENT_KEY in head:
        return True
    tail, seen = head[-len(AGENT_KEY):], len(head)
    while True:
        block = stream.read(chunk)
        if not block:
            return False
        seen += len(block)
        window = tail + block
        if AGENT_KEY in window or seen > limit:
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


def _in_scope_workspace(event, automatic=None):
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return False
    workspace = pathlib.Path(cwd).resolve(strict=True)
    if not workspace.is_dir():
        return False
    if workspace.is_relative_to(ROOT):
        return True
    if automatic is None:
        automatic = _engine()[0]
    return automatic.is_registered_checkout(workspace)


# --------------------------------------------------------------------- shortlist index

def _kept(form, router):
    # Latin words need three letters; two are enough in Arabic or with a digit ("3d", "2d").
    short = router._ARABIC.search(form) or (re.search(r"[0-9]", form) and re.search(r"[a-z]", form))
    return len(form) >= (2 if short else 3)


def _terms(text, router):
    """Catalog terms of text: normalized words as written. A catalog word is never prefix-stripped."""
    return {token for token in router.normalize(text) if _kept(token, router)}


def _phrase_words(text, router):
    """Per word of a catalog phrase, the one form a prompt word must be able to read as."""
    return tuple(frozenset({token}) for token in router.normalize(text) if _kept(token, router))


def _prompt_words(text, router):
    """Per prompt word, every reading the router accepts: the word and the word without attached prefixes.

    This is gaie_router._find's rule: only the spoken word may carry a prefix, so «لفيديوهات» reads as
    «فيديوهات», while a catalog word such as «فيديوهات» is never cut down to «يديوهات».
    """
    words = []
    for token in router.normalize(text):
        forms = frozenset(form for form in router._forms(token) if _kept(form, router))
        if forms:
            words.append(forms)
    return tuple(words)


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
    # Words a prompt may use -> catalog terms: mostly Arabic, plus English forms the tokenizer
    # keeps whole. It extends the router's own bilingual focus lexicon
    # (governance/policies/gaie-routes.json "focus"). Phrase words are written bare, without
    # «ال» or another attached prefix: a prompt word may carry one, a phrase word may not.
    ("تبعيات|اعتماديات|حزم|مكتبات", "dependency dependencies package packages library libraries"),
    ("سلسله توريد|سلسله امداد", "supply chain"),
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
    ("ثنائي لغه|يمين يسار", "bilingual arabic rtl"),
    ("مشهد|مشاهد", "scene scenes"),
    ("سينمايي|سينماييه|سينماييا", "cinematic"),
    ("ثلاثي ابعاد", "3d"),
    # «متاحة» alone is everyday (below); next to motion or an interface it names accessibility.
    ("سهوله وصول|امكانيه وصول|حركه متاحه|واجهه متاحه|واجهات متاحه", "accessible accessibility"),
    ("تقليل حركه|prefers-reduced-motion", "reduced"),
    ("نموذج|نماذج|وكيل", "model models agent"),
    ("تكلفه|تكاليف|فوتره", "cost"),
    ("سجلات|مراقبه|قياس", "logs observability metrics"),
    ("توثيق|وثائق", "documentation docs"),
)
# Everyday words: they still rank the skills a prompt reaches, but their hits never count
# toward MIN_MATCHED_TERMS, so «ما أفضل منتج عربي؟» reaches nothing.
EVERYDAY = (
    ("عربي|عربيه", "arabic"),
    ("متاحه|اتاحه", "accessible accessibility"),
    ("منتج|منتجات", "product products"),
    ("ترجمه|ترجمات", "bilingual"),
)
EVERYDAY_LATIN = "arabic product products"


def _lexicon(root, router):
    """(alternatives, catalog terms, everyday): each alternative is the phrase a prompt must contain."""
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
        groups.append(([_phrase_words(p, router) for p in arabic], _terms(latin, router), False))
    for table, everyday in ((GLOSSARY, False), (EVERYDAY, True)):
        for alternatives, latin in table:
            groups.append(([_phrase_words(p, router) for p in alternatives.split("|")], _terms(latin, router), everyday))
    return [([alt for alt in alts if alt], latin, everyday) for alts, latin, everyday in groups if any(alts) and latin]


def _everyday_words(router):
    words = _terms(EVERYDAY_LATIN, router)
    for alternatives, _ in EVERYDAY:
        words |= {token for phrase in alternatives.split("|") for token in _terms(phrase, router)}
    return frozenset(words)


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
    return {"rows": rows, "stop": stop, "lexicon": _lexicon(root, router), "everyday": _everyday_words(router)}


def _distinct_terms(origins, need):
    """How many units can each take a prompt word no other takes (a matching), up to need."""
    owner = {}

    def place(number, seen):
        for word in origins[number]:
            if word not in seen:
                seen.add(word)
                if word not in owner or place(owner[word], seen):
                    owner[word] = number
                    return True
        return False

    placed = 0
    for number in range(len(origins)):
        if placed >= need:
            break
        placed += place(number, set())
    return placed


def _units(prompt, index, router):
    """(query, units, everyday units, origin): origin maps a unit to the prompt words behind it.

    The query is every reading of every prompt word that is not a stopword. Units are one
    per prompt word (all its readings) and one per lexicon group the prompt names. A group's
    alternative is named when each of its words is a reading of some prompt word: «لفيديوهات»
    names «فيديوهات». Everyday units, from the EVERYDAY table or an everyday prompt word, never
    count toward MIN_MATCHED_TERMS. A unit named both ways counts.
    """
    words = [forms for forms in _prompt_words(prompt[:MAX_PROMPT_CHARS], router) if not forms & index["stop"]]
    query = set().union(*words)
    kinds, origin = {}, {}

    def add(unit, everyday, behind):
        kinds[unit] = kinds.get(unit, True) and everyday
        origin[unit] = origin.get(unit, frozenset()) | behind

    for number, forms in enumerate(words):
        add(forms, bool(forms & index["everyday"]), frozenset({number}))
    for alternatives, latin, everyday in index["lexicon"]:
        named = [alt for alt in alternatives if all(word & query for word in alt)]
        if named:
            # An everyday word of the phrase («متاحة» in «حركة متاحة») stands behind nothing.
            behind = frozenset(number for number, forms in enumerate(words)
                               for alt in named for word in alt
                               if word & forms and not forms & index["everyday"])
            add(frozenset(latin), everyday, behind)
    units = sorted(kinds, key=sorted)
    return query, units, {unit for unit in units if kinds[unit]}, origin


def shortlist(prompt, index, router, limit=SHORTLIST):
    rows = index["rows"]
    query, units, everyday, origin = _units(prompt, index, router)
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
        pool = row["terms"]
        bonus = 0.0
        if row["triggers"] is not None:
            # On-demand rows keep the #72 rule: every trigger group must match the prompt.
            if not all(group & (query | every) for group in row["triggers"]):
                continue
            hits += [group & (query | every) for group in row["triggers"]]
            pool = pool.union(*row["triggers"])
            bonus = 100.0
        # Each counted term needs a prompt word of its own that is not an everyday word:
        # a group named only by an everyday word («العربي») adds nothing, a word behind
        # several units («السينمائي»: its own, a glossary group and a focus group) counts
        # once, and a phrase of two words («الذكاء الاصطناعي») alone is one term.
        if _distinct_terms([origin[unit] for unit in units if unit & pool and unit not in everyday],
                           MIN_MATCHED_TERMS) < MIN_MATCHED_TERMS:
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
    router, automatic = _router(), None
    if _may_be_command(event.get("prompt"), router):
        automatic, automatic_hooks, _ = _engine()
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
    return _git_dir(root) / "gaie-f1" / GRANT_NAME


def _protected(value):
    """True when a grant path is, holds or lies inside a gate file, the mode's folder or
    the engine the hooks import, or names a file that would shadow that engine."""
    rel = value.rstrip("/").casefold()  # case-insensitive file systems alias ".Claude"
    return (any(rel == p or p.startswith(rel + "/") or rel.startswith(p + "/")
                for p in (entry.casefold() for entry in PROTECTED))
            or rel.startswith(tuple(prefix.casefold() for prefix in SHADOWED)))


def _valid_path(value):
    if not isinstance(value, str) or not SAFE_PATH.fullmatch(value):
        return False
    parts = value.rstrip("/").split("/")
    return (not value.startswith("/") and all(part not in ("", ".", "..") for part in parts)
            and parts[0].casefold() != ".git" and not _protected(value))


def _valid_command(argv):
    # A word with a space can never match: the gate splits the command on spaces and
    # refuses quotes, so such a grant would only look usable.
    return (isinstance(argv, list) and 1 <= len(argv) <= MAX_COMMAND_WORDS
            and all(isinstance(word, str) and word and " " not in word and not SHELL_META.search(word)
                    for word in argv))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _valid_lease(value):
    """A grant's lease record: None (a --no-lease grant) or the fields lease_binding writes."""
    if value is None:
        return True
    if not isinstance(value, dict) or set(value) != set(LEASE_FIELDS):
        return False
    for key, kind in LEASE_FIELDS.items():
        if isinstance(value[key], bool) or not isinstance(value[key], kind):
            return False
    return (TASK_ID.fullmatch(value["task"]) is not None and LEASE_ID.fullmatch(value["lease_id"]) is not None
            and value["engine"] in ENGINES and _number(value["expires_at"]) and value["task_version"] >= 0)


def _open_regular(path, follow=True):
    """Open a regular file for reading without blocking on a FIFO or a device."""
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0) | (0 if follow else os.O_NOFOLLOW)
    fd = os.open(path, flags)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(f"not a regular file: {path}")
    return os.fdopen(fd, "rb")


def _plain_folder(folder):
    """Refuse a grant folder that is a link or not a directory: the gate would follow it."""
    info = os.lstat(folder)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"{folder.name} is not a plain directory; remove it")
    return folder


def read_grant_bytes(root=ROOT):
    """The grant file's bytes: a regular file, not a link, at most MAX_GRANT_FILE_BYTES, in a plain folder."""
    path = grant_file(root)
    _plain_folder(path.parent)
    with _open_regular(path, follow=False) as handle:
        raw = handle.read(MAX_GRANT_FILE_BYTES + 1)
    if len(raw) > MAX_GRANT_FILE_BYTES:
        raise ValueError("grant file too large")
    return raw


def _valid_paths(paths):
    return isinstance(paths, list) and 1 <= len(paths) <= MAX_GRANT_PATHS and all(_valid_path(p) for p in paths)


def load_grant(root=ROOT, now=None):
    try:
        grant = json.loads(read_grant_bytes(root))
    except (OSError, ValueError):
        return None
    now = now if now is not None else time.time()
    # The lifetime is bounded from now, not only from created_at: a grant file whose
    # created_at lies in the future would otherwise outlive the hour.
    if (not isinstance(grant, dict) or grant.get("schema") != GRANT_SCHEMA or grant.get("root") != str(root)
            or not _number(grant.get("expires_at")) or not _number(grant.get("created_at"))
            or not 0 < grant["expires_at"] - grant["created_at"] <= MAX_GRANT_SECONDS
            or grant["created_at"] > now + CLOCK_SKEW_SECONDS
            or not 0 < grant["expires_at"] - now <= MAX_GRANT_SECONDS):
        return None
    commands, lease = grant.get("commands"), grant.get("lease")
    if (not _valid_paths(grant.get("paths")) or not isinstance(commands, list)
            or len(commands) > MAX_GRANT_COMMANDS or not all(_valid_command(c) for c in commands)
            or not _valid_lease(lease) or (lease is not None and grant["expires_at"] > lease["expires_at"])):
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
    return None if rel in ("", ".") or rel.split("/")[0].casefold() == ".git" else rel


def _git(root, *args, index=None):
    # The repository config can redirect the work tree, hide files (core.excludesFile,
    # untracked cache, fsmonitor) or replace objects; the options below override each.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", "--no-optional-locks", "--no-replace-objects", f"--git-dir={_git_dir(root)}",
         f"--work-tree={root}", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
         "-c", "core.untrackedCache=false", "-c", f"core.excludesFile={os.devnull}", *args],
        cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True).stdout


def _common_dir(root):
    common = pathlib.Path(_git(root, "rev-parse", "--git-common-dir").decode().strip())
    return common if common.is_absolute() else (root / common).resolve()


def _tree(root, head):
    """The grant commit's files as {path: (mode, object id, size)}, and a digest of that listing."""
    listing = _git(root, "ls-tree", "-r", "-l", "-z", "--full-tree", head)
    files = {}
    for entry in filter(None, listing.split(b"\0")):
        match = TREE_ENTRY.fullmatch(entry)
        if not match:
            raise ValueError("unreadable tree entry")
        size = None if match.group(4) == b"-" else int(match.group(4))
        files[os.fsdecode(match.group(5))] = (match.group(1).decode(), match.group(3).decode(), size)
    return files, hashlib.sha256(listing).hexdigest()


def _blob(path, mode, algorithm, size):
    """The Git object id the work-tree file would have, with no filter applied, or None.

    A file whose size differs from the commit's is changed without being read, and the
    read stops as soon as a file grows past that size.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if mode == "120000":
        data = os.fsencode(os.readlink(path)) if stat.S_ISLNK(info.st_mode) else None
        if data is None:
            return None
        return hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest()
    if (not stat.S_ISREG(info.st_mode) or ("100755" if info.st_mode & stat.S_IXUSR else "100644") != mode
            or size is None or info.st_size != size):
        return None
    digest = hashlib.new(algorithm)
    digest.update(b"blob %d\0" % size)
    read = 0
    try:
        with _open_regular(path, follow=False) as handle:
            while True:
                block = handle.read(READ_CHUNK)
                if not block:
                    break
                read += len(block)
                if read > size:
                    return None
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest() if read == size else None


def _changed(root, head, tree=None):
    """Paths whose work-tree state differs from the commit head, untracked files included.

    The index is never read: assume-unchanged and skip-worktree flags, staged files and
    clean filters cannot hide a change. Untracked files are listed against an empty
    index with only the .gitignore files, plus every .gitignore that is not in the
    commit, so a new one cannot hide itself or the files it ignores unseen.
    """
    files = tree if tree is not None else _tree(root, head)[0]
    algorithm = "sha256" if len(head) == 64 else "sha1"
    names = {rel for rel, (mode, oid, size) in files.items()
             if mode != "160000" and _blob(root / rel, mode, algorithm, size) != oid}
    with tempfile.TemporaryDirectory() as scratch:
        index = pathlib.Path(scratch) / "index"
        untracked = _git(root, "ls-files", "-z", "--others", "--exclude-per-directory=.gitignore", index=index)
        ignores = _git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-per-directory=.gitignore",
                       "--", ":(glob)**/.gitignore", index=index)
    names |= {os.fsdecode(name) for name in (untracked + b"\0" + ignores).split(b"\0") if name} - set(files)
    return sorted(names)


def _digest(root, rel):
    """sha256 of a path's bytes (a link adds its target text), None when it is missing.

    A FIFO, device or directory is never read, so hand-in cannot hang on one. A file
    larger than MAX_DIGEST_BYTES is not read whole: it gets TOO_LARGE, which never
    compares equal, so it always counts as changed. A link to something that is not a
    regular file keeps its target text in the result, so retargeting it is a change.
    """
    path = pathlib.Path(root) / rel
    digest = hashlib.sha256()
    link = False
    try:
        if os.path.islink(path):
            link = True
            digest.update(b"link:" + os.fsencode(os.readlink(path)) + b"\0")
        elif not os.path.lexists(path):
            return None
        with _open_regular(path) as handle:
            if os.fstat(handle.fileno()).st_size > MAX_DIGEST_BYTES:
                return TOO_LARGE
            read = 0
            for block in iter(lambda: handle.read(READ_CHUNK), b""):
                read += len(block)
                if read > MAX_DIGEST_BYTES:
                    return TOO_LARGE
                digest.update(block)
    except FileNotFoundError:
        return digest.hexdigest()  # a link whose target is missing
    except OSError:
        return "not-a-regular-file:" + digest.hexdigest() if link else "not-a-regular-file"
    return digest.hexdigest()


def _state(root, rel):
    """`_digest` of a path plus its executable bit: what a baseline entry compares.

    Git records only whether the owner may execute a regular file, so only that bit is
    added. A path whose content is unchanged but whose mode flipped is then a change.
    """
    digest = _digest(root, rel)
    if digest is None or digest == TOO_LARGE:
        return digest
    try:
        info = os.lstat(pathlib.Path(root) / rel)
    except OSError:
        return digest
    return digest + "+x" if stat.S_ISREG(info.st_mode) and info.st_mode & 0o100 else digest


def _same(before, now):
    return before == now and before != TOO_LARGE


def grant_bytes(grant):
    return (json.dumps(grant, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _canonical_sha(value):
    # ASCII escapes: a file name that is not UTF-8 (a lone surrogate after fsdecode) hashes too.
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                          .encode("ascii")).hexdigest()


@contextlib.contextmanager
def _grant_lock(root):
    """Hold an exclusive lock on <git-dir>/gaie-f1/grant.lock; yield the plain grant folder."""
    import fcntl  # imported here: the tool gate never needs it
    folder = grant_file(root).parent
    with contextlib.suppress(FileExistsError):
        os.mkdir(folder, 0o700)
    _plain_folder(folder)
    fd = os.open(folder / "grant.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
                 | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("the grant lock is not a regular file")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield folder
    finally:
        os.close(fd)  # closing the descriptor releases the lock


def lease_binding(state_dir, task, lease_id, paths, root=ROOT, now=None):
    """The engineering_os.orchestration lease a grant is bound to, checked in the private store.

    The task must be active under that lease for at least another minute, on the branch
    checked out here, and its paths must cover every granted path.
    """
    now = now if now is not None else time.time()
    if not isinstance(lease_id, str) or not LEASE_ID.fullmatch(lease_id):
        raise ValueError("--lease takes the 32-character lease id that orchestration claim printed")
    state_dir = pathlib.Path(state_dir).absolute()
    if not (state_dir / "state.json").is_file():
        raise ValueError("--state-dir holds no orchestration store")
    _import_checkout(MODE_DIR.parents[1])  # the hub that ships this file ships the store's code
    from engineering_os import orchestration
    try:
        record = orchestration.TaskStore(state_dir).snapshot()["tasks"].get(task)
    except (orchestration.CoordinationError, OSError) as error:
        raise ValueError(f"the orchestration store cannot be read: {error}") from None
    if (record is None or record["status"] != "active" or not record["lease"]
            or record["lease"]["id"] != lease_id):
        raise ValueError("the task has no active lease with that id: claim it first")
    if record["lease"]["expires_at"] <= now + 60:
        raise ValueError("the lease ends within a minute: renew it first")
    try:
        branch = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD").decode().strip()
    except subprocess.CalledProcessError:
        branch = ""
    if branch != record["branch"]:
        raise ValueError(f"the checkout is on {branch or 'a detached HEAD'}; the lease is for {record['branch']}")
    outside = [p for p in paths if not _within(p.rstrip("/"), record["paths"])]
    if outside:
        raise ValueError("granted paths outside the leased task's paths: " + ", ".join(outside))
    return {"task": task, "lease_id": lease_id, "task_version": record["version"], "branch": record["branch"],
            "engine": record["owner"]["engine"], "actor": record["owner"]["id"],
            "expires_at": record["lease"]["expires_at"]}


def write_grant(task, paths, commands, ttl, root=ROOT, now=None, lease=None):
    """Write the grant and return it. Its file digest is sha256(grant_bytes(grant)).

    One writer at a time: while a grant is active a new one is refused, so a running
    specialist never finds another item's paths in place of its own. Revoke it first.
    The check and the rename happen under one lock. With a lease (lease_binding), the
    grant ends no later than the lease.
    """
    now = now if now is not None else time.time()
    if not isinstance(ttl, int) or isinstance(ttl, bool) or not 60 <= ttl <= MAX_GRANT_SECONDS:
        raise ValueError(f"grant needs a ttl of 60 to {MAX_GRANT_SECONDS} seconds")
    if not isinstance(task, str) or not TASK_ID.fullmatch(task):
        raise ValueError("grant needs a safe task id")
    if lease is not None and (not _valid_lease(lease) or lease["task"] != task):
        raise ValueError("the lease belongs to another task")
    paths = sorted(set(paths or ()))
    try:
        argv = [shlex.split(command) for command in commands]
    except ValueError:
        raise ValueError("grant commands must be plain words") from None
    if (not 1 <= len(paths) <= MAX_GRANT_PATHS or not all(_valid_path(p) for p in paths)
            or len(argv) > MAX_GRANT_COMMANDS or not all(_valid_command(a) for a in argv)):
        raise ValueError(f"grant needs 1 to {MAX_GRANT_PATHS} literal repository paths outside the gate files "
                         f"and at most {MAX_GRANT_COMMANDS} commands of 1 to {MAX_COMMAND_WORDS} plain words")
    expires = now + ttl if lease is None else min(now + ttl, lease["expires_at"])
    if expires - now < 60:
        raise ValueError("the lease ends within a minute: renew it first")
    with _grant_lock(root) as folder:
        target = folder / GRANT_NAME
        try:
            info = os.lstat(target)
        except FileNotFoundError:
            info = None
        if info is not None and not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{GRANT_NAME} is not a regular file: remove it first")
        if load_grant(root, now) is not None:
            raise ValueError("a grant is active: hand it in and revoke it before granting another item")
        head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        if not COMMIT_ID.fullmatch(head):
            raise ValueError("HEAD is not a commit id")
        tree, tree_digest = _tree(root, head)
        grant = {"schema": GRANT_SCHEMA, "task": task, "root": str(root), "paths": paths, "commands": argv,
                 "head": head, "baseline": {rel: _state(root, rel) for rel in _changed(root, head, tree)},
                 "gate": {rel: _digest(root, rel) for rel in GATE_FILES},
                 "git": {"tree": tree_digest, "config": _digest(_common_dir(root), "config")},
                 "lease": lease, "created_at": now, "expires_at": expires}
        fd, temporary = tempfile.mkstemp(prefix=".gs-grant-", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(grant_bytes(grant))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary)
            raise
    return grant


def hand_in(root=ROOT, expect=None):
    """Check the work done under the grant. With expect, the grant file must still have that digest."""
    try:
        result = _hand_in(root, expect)
    except Exception as error:  # a listing that times out, a Git error, a name it cannot read
        result = {"status": "hand-in-error", "error": type(error).__name__, "outside": [], "changed": []}
    result["receipt"] = {"kind": "f1-hand-in", "sha256": _canonical_sha(result)}
    return result


def _hand_in(root, expect):
    if not grant_file(root).exists() and not grant_file(root).is_symlink():
        return {"status": "no-grant", "outside": [], "changed": []}
    try:
        raw = read_grant_bytes(root)
    except (OSError, ValueError):
        return {"status": "invalid-grant", "outside": [], "changed": []}
    digest = hashlib.sha256(raw).hexdigest()
    if expect is not None and digest != expect:
        return {"status": "grant-changed", "grant_sha256": digest, "outside": [], "changed": []}
    try:
        grant = json.loads(raw)
        head, paths, baseline = grant["head"], grant["paths"], grant["baseline"]
        gate, git_state, lease = grant["gate"], grant["git"], grant["lease"]
        digest_value = lambda value: value is None or isinstance(value, str)
        if not (isinstance(head, str) and COMMIT_ID.fullmatch(head) and _valid_paths(paths)
                and isinstance(baseline, dict) and all(_valid_name(rel) and digest_value(value)
                                                       for rel, value in baseline.items())
                and isinstance(gate, dict) and set(gate) == set(GATE_FILES) and all(map(digest_value, gate.values()))
                and isinstance(git_state, dict) and set(git_state) == {"tree", "config"}
                and isinstance(git_state["tree"], str) and digest_value(git_state["config"])
                and _valid_lease(lease)):
            raise ValueError("malformed grant")
    except (ValueError, TypeError, KeyError):
        return {"status": "invalid-grant", "grant_sha256": digest, "outside": [], "changed": []}
    head_fields = {"task": grant.get("task"), "lease": lease, "grant_sha256": digest}
    try:
        tree, tree_digest = _tree(root, head)
        config = _digest(_common_dir(root), "config")
        git_changed = [] if tree_digest == git_state["tree"] else ["tree"]
        git_changed += [] if _same(git_state["config"], config) else ["config"]
    except (OSError, ValueError, subprocess.SubprocessError):
        tree, git_changed = None, ["tree"]
    if git_changed:
        return {"status": "git-changed", **head_fields, "git_changed": git_changed, "outside": [], "changed": []}
    changed = []
    for rel in sorted(set(_changed(root, head, tree)) | set(baseline)):
        if rel in baseline and _same(baseline[rel], _state(root, rel)):
            continue
        changed.append(rel)
    outside = [rel for rel in changed if not _within(rel, paths)]
    gate_changed = [rel for rel in GATE_FILES if not _same(gate[rel], _digest(root, rel))]
    ignores = [rel for rel in changed if rel.rpartition("/")[2].casefold() == ".gitignore"]
    if ignores:
        # A .gitignore decides which untracked files hand-in sees; one that changed or
        # appeared under the grant makes that list untrustworthy.
        return {"status": "git-changed", **head_fields, "git_changed": [".gitignore"], "changed": changed,
                "outside": outside, "gate_changed": gate_changed}
    status = "gate-changed" if gate_changed else "out-of-scope" if outside else "in-scope"
    return {"status": status, **head_fields, "changed": changed, "outside": outside, "gate_changed": gate_changed}


def _valid_name(rel):
    # A baseline name comes from Git: any relative path without empty, . or .. parts.
    return (isinstance(rel, str) and rel and not rel.startswith("/") and "\0" not in rel
            and all(part not in ("", ".", "..") for part in rel.split("/")))


def _remove(target):
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(info.st_mode):
        with contextlib.suppress(OSError):
            os.rmdir(target)  # a directory that is not empty stays; the gate never reads it as a grant
    else:
        os.unlink(target)


def revoke(root=ROOT, expect=None):
    """Remove the grant. Returns False when expect was given and the grant had another digest.

    The grant is removed either way: one that changed under its specialist must go too,
    and removing one can only refuse writes. With nothing there, returns True.
    """
    try:
        with _grant_lock(root) as folder:
            return _revoke_in(root, folder, expect)
    except (OSError, ValueError):
        # The lock is only there to order writers. An unusable lock file must not keep a
        # grant alive: remove it without the lock, unless the folder itself is unsafe.
        folder = grant_file(root).parent
        if not os.path.lexists(folder):
            return True  # no folder, no grant
        _plain_folder(folder)
        return _revoke_in(root, folder, expect)


def _revoke_in(root, folder, expect):
    matched = True
    if expect is not None:
        try:
            matched = hashlib.sha256(read_grant_bytes(root)).hexdigest() == expect
        except FileNotFoundError:
            return True
        except (OSError, ValueError):
            matched = False  # not a readable grant, so not the expected one; it goes too
    _remove(folder / GRANT_NAME)
    return matched


# --------------------------------------------------------------------- tool gate

def load_tool_map(path=TOOL_MAP):
    """The shared tool map, validated. A map that fails any check is not used."""
    with _open_regular(path, follow=False) as handle:
        raw = handle.read(MAX_TOOL_MAP_BYTES + 1)
    if len(raw) > MAX_TOOL_MAP_BYTES:
        raise ValueError("tool map too large")
    data = json.loads(raw)
    roles, tools = (data.get("roles"), data.get("tools")) if isinstance(data, dict) else (None, None)
    if (not isinstance(data, dict) or data.get("schema") != TOOL_MAP_SCHEMA
            or data.get("refused_for_every_subagent") != "context7"
            or not isinstance(roles, dict) or not roles or not isinstance(tools, dict) or not tools
            or not all(isinstance(k, str) and v in ("specialist", "verifier") for k, v in roles.items())):
        raise ValueError("malformed tool map")
    for name, entry in tools.items():
        kind = entry.get("class") if isinstance(entry, dict) else None
        engines = entry.get("engines") if isinstance(entry, dict) else None
        if (not isinstance(name, str) or CONTEXT7.search(name) or kind not in TOOL_CLASSES
                or not isinstance(engines, list) or not engines or not set(engines) <= ENGINES
                or (TOOL_CLASSES[kind] and not isinstance(entry.get("field"), str))):
            raise ValueError(f"malformed tool map entry {name!r}")
    return data


def _patch_paths(text):
    """Every path an apply_patch text adds, updates, deletes or moves to; [] when there is none."""
    if not isinstance(text, str):
        return []
    return [path.rstrip("\r") for path in PATCH_TARGET.findall(text)]


def tool_decision(event, root=ROOT, now=None, tool_map=None):
    """Return a refusal reason, or None to leave the call to the normal permission flow."""
    agent_id = event.get("agent_id")
    if agent_id is None:
        return None
    agent_type = event.get("agent_type")
    tool = event.get("tool_name")
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if not isinstance(tool, str):
        return "F1: a subagent tool call without a tool name is refused."
    resource = (tool_input.get("server"), tool_input.get("uri")) if tool in MCP_RESOURCE_TOOLS else ()
    if CONTEXT7.search(tool) or any(isinstance(value, str) and CONTEXT7.search(value) for value in resource):
        return "F1: Context7 is used only from the main session, never through an agent."
    try:
        policy = tool_map if tool_map is not None else load_tool_map()
    except (OSError, ValueError):
        return "F1: the shared tool map cannot be read; subagent tool calls are refused."
    # A plugin's agent reports a scoped name such as "gaie:gaie-specialist"; a plain
    # agent name cannot contain ":". Any scope with a GAIE role's name gets that role.
    name = agent_type.rpartition(":")[2].strip() if isinstance(agent_type, str) else ""
    typed = bool(name)  # "", "  " or "plugin:" names no agent: treated as no agent type
    role = policy["roles"].get(name) if typed else None
    entry = policy["tools"].get(tool)
    kind = entry["class"] if entry else None
    if role and tool_input.get("_host") is not None:
        # The gate and hand-in vouch for this machine's checkout only; `_host` runs the call elsewhere.
        return f"F1: {name} works only in this checkout; {tool} on another machine (_host) is refused."
    if kind == "report":
        return None
    if not typed and kind != "read":
        # A served call (a tool call run here for another session) carries an agent id but no agent
        # type, so no role can be checked: it may read, nothing more.
        return f"F1: a subagent call with no agent type may only read; {tool} is refused."
    if role == "verifier":
        return None if kind == "read" else f"F1: {name} is read-only; {tool} is refused."
    if role != "specialist" or kind == "read":
        return None
    grant = load_grant(root, now)
    if grant is None:
        return f"F1: {name} has no active write grant from the orchestrator; writes are refused."
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else str(root)
    if kind == "write":
        target = tool_input.get(entry["field"])
        rel = _relative(target, cwd, root) if isinstance(target, str) and target else None
        if rel is not None and _within(rel, grant["paths"]):
            return None
        return f"F1: {tool} is outside the paths granted for task {grant['task']}; refused."
    if kind == "patch":
        targets = _patch_paths(tool_input.get(entry["field"]))
        rels = [_relative(target, cwd, root) if target else None for target in targets]
        if rels and all(rel is not None and _within(rel, grant["paths"]) for rel in rels):
            return None
        return f"F1: {tool} touches a path outside the paths granted for task {grant['task']}; refused."
    if kind == "shell":
        command = tool_input.get(entry["field"])
        if isinstance(command, str) and not SHELL_META.search(command):
            try:
                if shlex.split(command) in grant["commands"]:
                    return None
            except ValueError:
                pass
        return f"F1: {tool} for {name} runs only a command granted for task {grant['task']}; refused."
    return f"F1: {name} may not use {tool}."


# --------------------------------------------------------------------- entry points

def _deny(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}, ensure_ascii=True))


def _tool_hook():
    """Decide one PreToolUse event: print `{}` or a JSON deny, and exit 0.

    settings.json runs fallback.py unless this prints a JSON object, and by then this
    process may have consumed the event, so nothing but that object may stand for a
    decision.
    """
    raw, oversized, reason = b"", False, None
    try:
        raw = _read(MAX_TOOL_EVENT_BYTES)
        if len(raw) > MAX_TOOL_EVENT_BYTES:
            # Too large to parse. A subagent's event is refused; the main session's
            # (a very large Write) keeps the normal permission flow. If the scan
            # itself fails, the event is refused: it was not shown to be the main session's.
            oversized = True
            if _subagent_marker_in_rest(raw):
                reason = "F1: the subagent tool event is too large for the gate; refused."
        else:
            reason = tool_decision(_parse(raw, MAX_TOOL_EVENT_BYTES))
    except BaseException:
        if oversized or AGENT_KEY in raw or not raw:
            reason = "F1: the tool gate failed for a subagent call; refused."
    # Always one JSON object: settings.json treats any other output as a hook.py that
    # did not run to the end, and hands the call to fallback.py.
    if reason:
        _deny(reason)
    else:
        print("{}")
    return 0


def _hook(mode):
    if mode == "tool":
        return _tool_hook()
    try:
        event = _parse(_read())
        if event.get("hook_event_name") == "SessionStart" and mode == "start":
            _emit("SessionStart", start_context(event))
        elif event.get("hook_event_name") == "UserPromptSubmit" and mode == "prompt":
            _emit("UserPromptSubmit", prompt_context(event))
    except Exception:
        pass  # advisory: a failed read or route leaves the turn usable
    return 0


EXPECT_HELP = "--expect takes the 64-character sha256 that grant printed"


def _well_formed(value):
    return value is None or bool(COMMIT_ID.fullmatch(value)) and len(value) == 64


def main(argv):
    if len(argv) == 1 and argv[0] in ("start", "prompt", "tool"):
        return _hook(argv[0])
    import argparse
    parser = argparse.ArgumentParser(prog="hook.py", description="F1 specialist grant for Claude Code and Codex.")
    sub = parser.add_subparsers(dest="action", required=True)
    grant = sub.add_parser("grant")
    grant.add_argument("--task", required=True)
    grant.add_argument("--path", action="append", required=True)
    grant.add_argument("--command", action="append", default=[])
    grant.add_argument("--ttl", type=int, default=3600)
    grant.add_argument("--state-dir", help="the private engineering_os.orchestration store")
    grant.add_argument("--lease", help="the lease id orchestration claim printed for --task")
    grant.add_argument("--no-lease", action="store_true", help="local checks only: grant without a lease")
    sub.add_parser("revoke").add_argument("--expect", metavar="SHA256",
                                          help="exit 1 unless the grant removed has this sha256")
    sub.add_parser("hand-in").add_argument("--expect", required=True, metavar="SHA256",
                                           help="the sha256 that grant printed")
    sub.add_parser("shortlist").add_argument("prompt")
    args = parser.parse_args(argv)
    if args.action == "grant":
        if args.no_lease == bool(args.state_dir or args.lease) or bool(args.state_dir) != bool(args.lease):
            parser.error("grant needs --state-dir and --lease from the item's orchestration claim, or --no-lease")
        try:
            lease = None if args.no_lease else lease_binding(args.state_dir, args.task, args.lease, args.path, root=ROOT)
            record = write_grant(args.task, args.path, args.command, args.ttl, root=ROOT, lease=lease)
        except ValueError as error:
            parser.error(str(error))
        except (OSError, subprocess.SubprocessError) as error:
            parser.error(f"grant failed: {type(error).__name__}: {error}")
        digest = hashlib.sha256(grant_bytes(record)).hexdigest()
        print(json.dumps({"task": record["task"], "paths": record["paths"], "expires_at": record["expires_at"],
                          "lease": record["lease"], "sha256": digest,
                          "receipt": {"kind": "f1-grant", "sha256": digest}}))
        return 0
    if args.action == "revoke":
        # A digest that cannot match, malformed or not, ends the grant all the same.
        well_formed = _well_formed(args.expect)
        try:
            matched = revoke(ROOT, args.expect if well_formed else None) and well_formed
        except (OSError, ValueError) as error:
            print(json.dumps({"status": "unsafe-grant-folder", "revoked": False, "reason": str(error)}))
            return 1
        if not matched:
            print(json.dumps({"status": "grant-changed", "revoked": True} if well_formed else
                             {"status": "malformed-expect", "revoked": True, "reason": EXPECT_HELP}))
            return 1
        return 0
    if args.action == "hand-in":
        try:
            if not _well_formed(args.expect):
                raise ValueError(EXPECT_HELP)
            result = hand_in(ROOT, args.expect)
        except Exception as error:  # never leave the grant in place behind a traceback
            result = {"status": "hand-in-error", "error": type(error).__name__, "outside": [], "changed": []}
            if str(error) == EXPECT_HELP:
                result["reason"] = EXPECT_HELP
            result["receipt"] = {"kind": "f1-hand-in", "sha256": _canonical_sha(result)}  # every status has one
        if result["status"] not in ("in-scope", "no-grant"):
            try:
                revoke(ROOT)  # a failed hand-in ends the grant: the specialist cannot keep writing
                result["revoked"] = True
            except (OSError, ValueError):
                result["revoked"] = False
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "in-scope" else 1
    _, _, router = _engine()
    picks = shortlist(args.prompt, build_index(ROOT, router), router)
    if picks:
        print(shortlist_context(picks))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
