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
       A plugin's scoped name ("gaie:gaie-specialist") gets the same role. Any error
       refuses when the event came from a subagent. Whether the host also refuses a
       call when the hook times out (10 s) is not verified.

grant / revoke / hand-in: the orchestrator's commands for the specialist grant.
       The grant lives in the Git directory, outside the tracked tree, at
       <git-dir>/gaie-f1/gs-grant.json. grant prints the file's SHA-256, and
       hand-in --expect SHA exits 1, and removes the grant, when the grant file no
       longer has that digest, when the Git data it compares against or a gate file
       (GATE_FILES) changed since the grant, or when a path changed since the grant
       lies outside the granted paths.

hand-in does not trust the index or Git's ignore and filter settings, which a
granted command can change: it hashes every file of the grant's commit from the
working tree itself, lists untracked files against an empty index with only the
.gitignore files, and refuses when the commit's tree or the repository config
changed since the grant.

This is advisory coordination plus a host-enforced tool gate. It is not an OS
sandbox: a granted test command can still write anywhere its process may write,
the grant file included, and hand-in is the check that catches it afterwards. It
checks the state at the moment it runs. Git-ignored files other than the gate files
are not checked.
"""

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
CLOCK_SKEW_SECONDS = 60
MAX_GRANT_FILE_BYTES = 256 * 1024
MAX_GRANT_PATHS = 64
MAX_GRANT_COMMANDS = 16
MAX_COMMAND_WORDS = 32
# Files that decide what the gate does. A granted command could rewrite them, and
# .claude/settings.local.json is git-ignored, so hand-in compares their digests.
GATE_FILES = (".claude/f1-automatic/hook.py", ".claude/f1-automatic/settings.json",
              ".claude/settings.json", ".claude/settings.local.json")
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TREE_ENTRY = re.compile(rb"(\d{6}) (\w+) ([0-9a-f]{40}|[0-9a-f]{64})\t(.+)", re.DOTALL)
SESSION_NOTE = (
    "F1 automatic mode (Claude Code). Answer an ordinary question directly, with no tool or agent. "
    "Before a gaie-specialist works an item, grant its paths with "
    "`python3 .claude/f1-automatic/hook.py grant --task ID --path P [--command CMD]`; after it returns, "
    "run `python3 .claude/f1-automatic/hook.py hand-in --expect SHA` (the sha256 grant printed) "
    "before gaie-verifier reviews, then `hook.py revoke --expect SHA`. A failed hand-in ends the grant. "
    "One writer at a time: grant refuses while another grant is active; verifiers may run in parallel. "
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


def _in_scope_workspace(event, automatic):
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return False
    workspace = pathlib.Path(cwd).resolve(strict=True)
    return workspace.is_dir() and (workspace.is_relative_to(ROOT) or automatic.is_registered_checkout(workspace))


# --------------------------------------------------------------------- shortlist index

def _kept(form, router):
    # Latin words need three letters; two are enough in Arabic or with a digit ("3d", "2d").
    short = router._ARABIC.search(form) or (re.search(r"[0-9]", form) and re.search(r"[a-z]", form))
    return len(form) >= (2 if short else 3)


def _word_forms(text, router):
    """Per word of text, the forms a prompt may show: the word itself or the word without its prefix."""
    words = []
    for token in router.normalize(text):
        forms = frozenset(form for form in (token, router._strip(token)) if _kept(form, router))
        if forms:
            words.append(forms)
    return tuple(words)


def _terms(text, router):
    return set().union(*_word_forms(text, router))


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
    # (governance/policies/gaie-routes.json "focus").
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
    ("عربي|عربيه|ثنائي اللغه|يمين لليسار", "bilingual arabic rtl"),
    ("مشهد|مشاهد", "scene scenes"),
    ("ثلاثي الابعاد", "3d"),
    ("متاحه|اتاحه|سهوله الوصول|امكانيه الوصول", "accessible accessibility"),
    ("تقليل حركه|prefers-reduced-motion", "reduced"),
    ("منتج|منتجات", "product"),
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
        groups.append(([_word_forms(p, router) for p in arabic], _terms(latin, router)))
    for alternatives, latin in GLOSSARY:
        groups.append(([_word_forms(p, router) for p in alternatives.split("|")], _terms(latin, router)))
    return [([alt for alt in alts if alt], latin) for alts, latin in groups if any(alts) and latin]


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
    """Query units: each prompt term alone, and each lexicon group the prompt names, as one unit.

    A group's alternative is named when the prompt shows every one of its words, in either form:
    «لفيديوهات» names «فيديوهات» although the prefix rule cuts the phrase word to «يديوهات».
    """
    query = _terms(prompt[:MAX_PROMPT_CHARS], router) - index["stop"]
    units = [frozenset({term}) for term in sorted(query)]
    for alternatives, latin in index["lexicon"]:
        if any(all(forms & query for forms in alt) for alt in alternatives):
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


def _open_regular(path, follow=True):
    """Open a regular file for reading without blocking on a FIFO or a device."""
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0) | (0 if follow else os.O_NOFOLLOW)
    fd = os.open(path, flags)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(f"not a regular file: {path}")
    return os.fdopen(fd, "rb")


def read_grant_bytes(root=ROOT):
    """The grant file's bytes: a regular file, not a link, at most MAX_GRANT_FILE_BYTES."""
    with _open_regular(grant_file(root), follow=False) as handle:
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
    commands = grant.get("commands")
    if (not _valid_paths(grant.get("paths")) or not isinstance(commands, list)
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
    """The grant commit's files as {path: (mode, object id)}, and a digest of that listing."""
    listing = _git(root, "ls-tree", "-r", "-z", "--full-tree", head)
    files = {}
    for entry in filter(None, listing.split(b"\0")):
        match = TREE_ENTRY.fullmatch(entry)
        if not match:
            raise ValueError("unreadable tree entry")
        files[os.fsdecode(match.group(4))] = (match.group(1).decode(), match.group(3).decode())
    return files, hashlib.sha256(listing).hexdigest()


def _blob(path, mode, algorithm):
    """The Git object id the work-tree file would have, with no filter applied, or None."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if mode == "120000":
        data = os.fsencode(os.readlink(path)) if stat.S_ISLNK(info.st_mode) else None
        if data is None:
            return None
        return hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest()
    if not stat.S_ISREG(info.st_mode) or ("100755" if info.st_mode & stat.S_IXUSR else "100644") != mode:
        return None
    digest = hashlib.new(algorithm)
    try:
        with _open_regular(path, follow=False) as handle:
            size = os.fstat(handle.fileno()).st_size
            digest.update(b"blob %d\0" % size)
            read = 0
            for block in iter(lambda: handle.read(READ_CHUNK), b""):
                read += len(block)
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
    names = {rel for rel, (mode, oid) in files.items()
             if mode != "160000" and _blob(root / rel, mode, algorithm) != oid}
    with tempfile.TemporaryDirectory() as scratch:
        index = pathlib.Path(scratch) / "index"
        untracked = _git(root, "ls-files", "-z", "--others", "--exclude-per-directory=.gitignore", index=index)
        ignores = _git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-per-directory=.gitignore",
                       "--", ":(glob)**/.gitignore", index=index)
    names |= {os.fsdecode(name) for name in (untracked + b"\0" + ignores).split(b"\0") if name} - set(files)
    return sorted(names)


def _digest(root, rel):
    """sha256 of a path's bytes (a link adds its target text), None when it is missing.

    A FIFO, device or directory is never read, so hand-in cannot hang on one.
    """
    path = pathlib.Path(root) / rel
    digest = hashlib.sha256()
    try:
        if os.path.islink(path):
            digest.update(b"link:" + os.fsencode(os.readlink(path)) + b"\0")
        elif not os.path.lexists(path):
            return None
        with _open_regular(path) as handle:
            for block in iter(lambda: handle.read(READ_CHUNK), b""):
                digest.update(block)
    except FileNotFoundError:
        return digest.hexdigest()  # a link whose target is missing
    except OSError:
        return "not-a-regular-file"
    return digest.hexdigest()


def _git_state(root, head):
    """What hand-in compares against: the commit's tree listing and the repository config."""
    return {"tree": _tree(root, head)[1], "config": _digest(_common_dir(root), "config")}


def grant_bytes(grant):
    return (json.dumps(grant, indent=2, sort_keys=True) + "\n").encode("utf-8")


def write_grant(task, paths, commands, ttl, root=ROOT, now=None):
    """Write the grant and return it. Its file digest is sha256(grant_bytes(grant)).

    One writer at a time: while a grant is active a new one is refused, so a running
    specialist never finds another item's paths in place of its own. Revoke it first.
    """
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
    if load_grant(root, now) is not None:
        raise ValueError("a grant is active: hand it in and revoke it before granting another item")
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    if not COMMIT_ID.fullmatch(head):
        raise ValueError("HEAD is not a commit id")
    tree, tree_digest = _tree(root, head)
    grant = {"schema": GRANT_SCHEMA, "task": task, "root": str(root), "paths": paths, "commands": argv,
             "head": head, "baseline": {rel: _digest(root, rel) for rel in _changed(root, head, tree)},
             "gate": {rel: _digest(root, rel) for rel in GATE_FILES},
             "git": {"tree": tree_digest, "config": _digest(_common_dir(root), "config")},
             "created_at": now, "expires_at": now + ttl}
    target = grant_file(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(grant_bytes(grant))
    os.replace(temporary, target)
    return grant


def hand_in(root=ROOT, expect=None):
    """Check the work done under the grant. With expect, the grant file must still have that digest."""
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
        gate, git_state = grant["gate"], grant["git"]
        digest_value = lambda value: value is None or isinstance(value, str)
        if not (isinstance(head, str) and COMMIT_ID.fullmatch(head) and _valid_paths(paths)
                and isinstance(baseline, dict) and all(_valid_name(rel) and digest_value(value)
                                                       for rel, value in baseline.items())
                and isinstance(gate, dict) and set(gate) == set(GATE_FILES) and all(map(digest_value, gate.values()))
                and isinstance(git_state, dict) and set(git_state) == {"tree", "config"}
                and isinstance(git_state["tree"], str) and digest_value(git_state["config"])):
            raise ValueError("malformed grant")
    except (ValueError, TypeError, KeyError):
        return {"status": "invalid-grant", "grant_sha256": digest, "outside": [], "changed": []}
    try:
        tree, tree_digest = _tree(root, head)
        git_changed = [name for name, now in (("tree", tree_digest), ("config", _digest(_common_dir(root), "config")))
                       if git_state[name] != now]
    except (OSError, ValueError, subprocess.SubprocessError):
        tree, git_changed = None, ["tree"]
    if git_changed:
        return {"status": "git-changed", "task": grant.get("task"), "grant_sha256": digest,
                "git_changed": git_changed, "outside": [], "changed": []}
    changed = []
    for rel in sorted(set(_changed(root, head, tree)) | set(baseline)):
        if rel in baseline and baseline[rel] == _digest(root, rel):
            continue
        changed.append(rel)
    outside = [rel for rel in changed if not _within(rel, paths)]
    gate_changed = [rel for rel in GATE_FILES if gate[rel] != _digest(root, rel)]
    status = "gate-changed" if gate_changed else "out-of-scope" if outside else "in-scope"
    return {"status": status, "task": grant.get("task"), "grant_sha256": digest,
            "changed": changed, "outside": outside, "gate_changed": gate_changed}


def _valid_name(rel):
    # A baseline name comes from Git: any relative path without empty, . or .. parts.
    return (isinstance(rel, str) and rel and not rel.startswith("/") and "\0" not in rel
            and all(part not in ("", ".", "..") for part in rel.split("/")))


def revoke(root=ROOT, expect=None):
    """Remove the grant. With expect, only while the grant file still has that digest.

    Returns True when no grant is left. A failed hand-in revokes without expect: a grant
    that changed under its specialist must go too, and removing one can only refuse writes.
    """
    target = grant_file(root)
    if expect is not None:
        try:
            if hashlib.sha256(read_grant_bytes(root)).hexdigest() != expect:
                return False
        except FileNotFoundError:
            return True
        except (OSError, ValueError):
            pass  # not a readable grant: nothing the gate would use, so it goes
    try:
        target.unlink()
    except FileNotFoundError:
        pass
    return True


# --------------------------------------------------------------------- tool gate

def tool_decision(event, root=ROOT, now=None):
    """Return a refusal reason, or None to leave the call to the normal permission flow."""
    agent_id = event.get("agent_id")
    if agent_id is None:
        return None
    agent_type = event.get("agent_type")
    # A plugin's agent reports a scoped name such as "gaie:gaie-specialist"; a plain
    # agent name cannot contain ":". Any scope with a GAIE role's name gets that role.
    role = agent_type.rpartition(":")[2] if isinstance(agent_type, str) else agent_type
    tool = event.get("tool_name")
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if not isinstance(tool, str):
        return "F1: a subagent tool call without a tool name is refused."
    if CONTEXT7.search(tool):
        return "F1: Context7 is used only from the main Claude session, never through an agent."
    if tool in REPORT_TOOLS:
        return None
    if role == VERIFIER:
        return None if tool in READ_TOOLS else f"F1: gaie-verifier is read-only; {tool} is refused."
    if role != SPECIALIST:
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
        raw, oversized = b"", False
        try:
            raw = _read(MAX_TOOL_EVENT_BYTES)
            if len(raw) > MAX_TOOL_EVENT_BYTES:
                # Too large to parse. A subagent's event is refused; the main session's
                # (a very large Write) keeps the normal permission flow. If the scan
                # itself fails, the event is refused: it was not shown to be the main session's.
                oversized = True
                if _subagent_marker_in_rest(raw):
                    sys.stderr.write("F1: the subagent tool event is too large for the gate; refused.\n")
                    return 2
                return 0
            reason = tool_decision(_parse(raw, MAX_TOOL_EVENT_BYTES))
        except Exception:
            if oversized or AGENT_KEY in raw or not raw:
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
    sub.add_parser("revoke").add_argument("--expect", metavar="SHA256",
                                          help="remove the grant only while it has this sha256")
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
        if args.expect is not None and (not COMMIT_ID.fullmatch(args.expect) or len(args.expect) != 64):
            parser.error("--expect takes the 64-character sha256 that grant printed")
        if not revoke(ROOT, args.expect):
            print(json.dumps({"status": "grant-changed", "revoked": False}))
            return 1
        return 0
    if args.action == "hand-in":
        if not COMMIT_ID.fullmatch(args.expect) or len(args.expect) != 64:
            parser.error("--expect takes the 64-character sha256 that grant printed")
        result = hand_in(ROOT, args.expect)
        if result["status"] not in ("in-scope", "no-grant"):
            revoke(ROOT)  # a failed hand-in ends the grant: the specialist cannot keep writing
            result["revoked"] = True
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "in-scope" else 1
    _, _, router = _engine()
    picks = shortlist(args.prompt, build_index(ROOT, router), router)
    if picks:
        print(shortlist_context(picks))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
