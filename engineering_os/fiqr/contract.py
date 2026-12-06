"""F1QuantumTask: the canonical FIQR task record and its fenced state machine.

A task is data. Validating one proves nothing about a host, an engine, a
provider or a quantum device. The checks reuse the coordination store's rules
(`engineering_os.orchestration`) for engines, branches, file scope and receipts,
so a task FIQR accepts is one that store accepts as well.

Every transition takes the caller's fencing token and an explicit clock in
milliseconds. A claim, and every expiry of a stale lease, issues a new token, so
a holder whose lease was taken away can no longer move the task. The functions
return a new record and never change their input. Persisting a record, and
serialising writers, is the store's job, not this module's. The clock is the
caller's: these functions cannot tell a wrong clock from a right one, so a store
must pass one trusted, monotonic clock to every call.

Evidence belongs to one attempt. A queued task carries none, a claim starts
with none, and completion needs receipts recorded during the attempt that
completes.
"""

import copy
import pathlib
import re
import unicodedata
from fractions import Fraction

from engineering_os import orchestration as _store

SCHEMA = "fiqr.task/1.0.0"

STATES = ("queued", "claimed", "running", "verifying", "retry_wait", "blocked",
          "completed", "failed", "cancelled")
TERMINAL = frozenset({"completed", "failed", "cancelled"})
LEASED = frozenset({"claimed", "running", "verifying"})
TRANSITIONS = {
    "queued": frozenset({"claimed", "cancelled", "blocked"}),
    "claimed": frozenset({"running", "queued", "cancelled", "failed"}),
    "running": frozenset({"verifying", "retry_wait", "failed", "cancelled", "blocked"}),
    "verifying": frozenset({"completed", "retry_wait", "failed", "blocked"}),
    "retry_wait": frozenset({"queued", "failed", "cancelled"}),
    "blocked": frozenset({"queued", "cancelled", "failed"}),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

REQUIRED = ("schema", "taskId", "repository", "baseSha", "branch", "worktree",
            "allowedPaths", "dependencies", "objective", "engine", "state",
            "fencingToken", "attempt", "maxAttempts", "maxRuntimeMs", "maxCostUsd",
            "acceptance", "evidence")
OPTIONAL = ("lease",)
BRANCH_PREFIX = {"claude-code": "claude/", "codex": "codex/"}

MAX_RUNTIME_MS = 24 * 3600 * 1000
MAX_LEASE_MS = 3600 * 1000
MAX_COST_USD = 10_000
MAX_DEPENDENCIES = 128
MAX_ACCEPTANCE = 50
MAX_ATTEMPTS = 20
# One plan, terminal tasks included; the scheduler takes at most 256 of them live
# (schedule.MAX_JOBS). Verification of 5ab95bb: 1024 tasks of 200 paths of 255 ASCII characters
# each take 13 to 17 s here, most of it the coordination store's own path checks, and about
# 120 MB beyond the records themselves (a process peak near 210 MB); the CLI's 4 MiB input
# limit holds about 80 such tasks. Verification of 4b29f85: paths under a folder such as
# .github, whose folded form holds ".git", take 22 to 25 s, since each part is then checked; and
# paths with a character outside the BMP (stored at 4 bytes each) made of characters that fold
# to three (U+FB03 to "ffi") take 600 to 650 MB beyond the records (a peak near 0.9 GB), as the
# folded keys are larger than the paths.
MAX_TASKS = 1024

OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?"
NAME = r"[A-Za-z0-9._-]{1,100}"
REPOSITORY = re.compile(rf"({OWNER})/({NAME})")
GITHUB = "https://github.com/"
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class ContractError(ValueError):
    """A task record or a transition the contract refuses."""


def exact_money(value):
    """An int, or a float read as the decimal it prints as (`float.__repr__`), as an exact Fraction.

    The one money rule: `validate-task`, `plan` and every schedule solver read money with it.
    """
    return Fraction(value) if isinstance(value, int) else Fraction(float.__repr__(float(value)))


def _call(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except _store.CoordinationError as exc:
        raise ContractError(str(exc)) from None


def _integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContractError(f"{name} must be an integer in [{minimum}, {maximum}]")
    return value


def _repository(value):
    """`owner/name`, or the same repository as a github.com URL; returns `owner/name`."""
    if not isinstance(value, str):
        raise ContractError("repository must be owner/name or a github.com URL")
    text = value
    if text.startswith(GITHUB):
        text = text[len(GITHUB):]
        text = text[:-1] if text.endswith("/") else text
        text = text[:-4] if text.endswith(".git") else text
    match = REPOSITORY.fullmatch(text)
    if not match or match.group(2) in {".", ".."} or match.group(2).endswith(".git"):
        raise ContractError("repository must be owner/name or a github.com URL")
    return text


# Code points HFS+ drops when it compares names, so `.g\u200cit` opens `.git` there (Git's own list).
HFS_IGNORED = frozenset(map(chr, (*range(0x200C, 0x2010), *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF)))
_HFS_DROP = dict.fromkeys(map(ord, HFS_IGNORED))


def _is_git(part):
    """`.git` as some file system would read the name.

    Case-insensitive systems read `.GIT`; Windows drops trailing dots and spaces and
    an alternate stream (`.git.`, `.git::$DATA`) and accepts the short name `GIT~1`;
    HFS+ ignores the code points in HFS_IGNORED.
    """
    name = "".join(char for char in part if char not in HFS_IGNORED)
    return name.split(":", 1)[0].rstrip(" .").casefold() in (".git", "git~1")


def _scope(value):
    paths = _call(_store._scope, value)
    for path in paths:
        # Verification of 5ab95bb: checking every part of 200 deep paths took about 40% of the time
        # a plan of 1024 such tasks needs (22 s without this test, 13 s with it, here). casefold maps
        # one code point at a time, so a part spells .git or git~1 only if the whole path, cleaned
        # and folded, contains it; that test is one pass in C.
        folded = path.translate(_HFS_DROP).casefold()
        if (".git" in folded or "git~1" in folded) and any(_is_git(part) for part in path.split("/")):
            raise ContractError("allowedPaths must not name a .git folder in any spelling")
    return paths


def _worktree(value, roots):
    _call(_store._text, value, 1024)
    path = pathlib.PurePosixPath(value)
    # Review of a50df05: Git and Windows read a backslash as a separator, so '.git\\hooks' and
    # '..\\..\\etc' would pass the .git and root checks; a worktree with one is refused, as a file scope is.
    if not path.is_absolute() or ".." in path.parts or "//" in value or "\\" in value or value != str(path) \
            or path == pathlib.PurePosixPath("/"):
        raise ContractError("worktree must be a normalised absolute path other than /, without backslashes")
    if any(_is_git(part) for part in path.parts[1:]):
        raise ContractError("worktree must not be inside a .git folder in any spelling")
    if roots is not None and not any(path == root or root in path.parents for root in roots):
        raise ContractError("worktree is outside every allowed root")
    return value


def _roots(allowed_roots):
    if allowed_roots is None:
        return None
    roots = []
    for root in allowed_roots:
        path = pathlib.PurePosixPath(root)
        if not path.is_absolute() or ".." in path.parts or str(path) != root or path == pathlib.PurePosixPath("/"):
            raise ContractError("allowed roots must be normalised absolute paths other than /")
        roots.append(path)
    if not roots:
        raise ContractError("an empty allowed-root list admits nothing")
    return roots


def _texts(value, name, limit, maximum, empty=False):
    if not isinstance(value, list) or len(value) > maximum or (not value and not empty):
        raise ContractError(f"{name} must be a list of 1 to {maximum} entries")
    result = [_call(_store._text, item, limit) for item in value]
    if len(set(result)) != len(result):
        raise ContractError(f"{name} has duplicates")
    return result


def _evidence(value):
    if not isinstance(value, list):
        raise ContractError("evidence must be a list of {kind, sha256} receipts")
    return _call(_store._receipts, value) if value else []


def _lease(value, state):
    if state not in LEASED:
        if value is not None:
            raise ContractError(f"a {state} task holds no lease")
        return None
    if not isinstance(value, dict) or set(value) != {"holder", "expiresAt"}:
        raise ContractError(f"a {state} task needs a lease of holder and expiresAt")
    return {"holder": _call(_store._slug, value["holder"]),
            "expiresAt": _integer(value["expiresAt"], "lease expiresAt", 0, 2**53 - 1)}


def validate_task(record, allowed_roots=None):
    """Return a normalised copy of `record`, or raise ContractError.

    `allowed_roots`, when given, must contain the worktree. The check is on the
    path text only: a runner must still resolve links before it trusts a folder.
    """
    if not isinstance(record, dict):
        raise ContractError("a task is a JSON object")
    unknown = set(record) - set(REQUIRED) - set(OPTIONAL)
    missing = [key for key in REQUIRED if key not in record]
    if unknown or missing:
        raise ContractError(f"task fields: unknown {sorted(unknown)}, missing {missing}")
    if record["schema"] != SCHEMA:
        raise ContractError(f"schema must be {SCHEMA}")
    if record["state"] not in STATES:
        raise ContractError("unknown state")
    engine = record["engine"]
    if not isinstance(engine, str) or engine not in _store.ENGINES:
        raise ContractError(f"engine must be one of {sorted(_store.ENGINES)}")
    branch = _call(_store._branch, record["branch"])
    if not branch.startswith(BRANCH_PREFIX[engine]):
        raise ContractError(f"a {engine} task works on a {BRANCH_PREFIX[engine]} branch")
    task_id = _call(_store._slug, record["taskId"])
    dependencies = record["dependencies"]
    if not isinstance(dependencies, list) or len(dependencies) > MAX_DEPENDENCIES:
        raise ContractError(f"dependencies must be a list of at most {MAX_DEPENDENCIES} task ids")
    dependencies = [_call(_store._slug, item) for item in dependencies]
    if len(set(dependencies)) != len(dependencies) or task_id in dependencies:
        raise ContractError("dependencies must be distinct and must not name the task itself")
    if not isinstance(record["baseSha"], str) or not COMMIT.fullmatch(record["baseSha"]):
        raise ContractError("baseSha must be a full lowercase commit id")
    cost = record["maxCostUsd"]
    _call(_store._number, cost, 0, MAX_COST_USD)
    micro = exact_money(cost) * 1_000_000
    if micro.denominator != 1:
        raise ContractError("maxCostUsd must have at most 6 decimals, the precision a plan counts money in")
    max_attempts = _integer(record["maxAttempts"], "maxAttempts", 1, MAX_ATTEMPTS)
    task = {
        "schema": SCHEMA,
        "taskId": task_id,
        "repository": _repository(record["repository"]),
        "baseSha": record["baseSha"],
        "branch": branch,
        "worktree": _worktree(record["worktree"], _roots(allowed_roots)),
        "allowedPaths": _scope(record["allowedPaths"]),
        "dependencies": sorted(dependencies),
        "objective": _call(_store._text, record["objective"], 2000),
        "engine": engine,
        "state": record["state"],
        "fencingToken": _integer(record["fencingToken"], "fencingToken", 0, 2**53 - 1),
        # Codex review of 09c9e17: attempts are counted from 0, and a retry is refused once attempt + 1
        # reaches maxAttempts, yet a record with attempt equal to maxAttempts passed and could be claimed.
        "attempt": _integer(record["attempt"], "attempt", 0, max_attempts - 1),
        "maxAttempts": max_attempts,
        "maxRuntimeMs": _integer(record["maxRuntimeMs"], "maxRuntimeMs", 1, MAX_RUNTIME_MS),
        "maxCostUsd": cost,
        "acceptance": _texts(record["acceptance"], "acceptance", 500, MAX_ACCEPTANCE),
        "evidence": _evidence(record["evidence"]),
    }
    lease = _lease(record.get("lease"), task["state"])
    if lease is not None:
        task["lease"] = lease
    if task["state"] == "completed" and not task["evidence"]:
        raise ContractError("a completed task carries its evidence receipts")
    if task["state"] in ("queued", "claimed", "retry_wait") and task["evidence"]:
        raise ContractError(f"a {task['state']} task carries no evidence: receipts belong to a running attempt")
    return task


def stale(task, now_ms):
    """Whether the task's lease has expired at `now_ms` (a task without a lease is never stale)."""
    _integer(now_ms, "now", 0, 2**53 - 1)
    lease = task.get("lease")
    return lease is not None and now_ms >= lease["expiresAt"]


def transition(record, to_state, *, token, now_ms, holder=None, lease_ms=None,
               evidence=None, done=frozenset()):
    """Move a validated task to `to_state` and return the new record.

    - `token` must equal the task's current fencing token.
    - A claim (queued to claimed) needs every dependency in `done`, a `holder`
      and a `lease_ms`. It issues the next token: the claimant's new token is
      `token + 1`.
    - Leaving a leased state needs the lease holder and an unexpired lease. A stale
      lease is only cleared by `expire`.
    - Evidence is recorded while running or verifying, and cleared whenever an attempt
      ends without completing, so completion needs receipts from the attempt that completes.
    """
    task = validate_task(record)
    now_ms = _integer(now_ms, "now", 0, 2**53 - 1)
    if to_state not in STATES:
        raise ContractError("unknown target state")
    if to_state not in TRANSITIONS[task["state"]]:
        raise ContractError(f"{task['state']} cannot move to {to_state}")
    if type(token) is not int or token != task["fencingToken"]:
        raise ContractError("fencing token does not match: the caller's claim is stale")
    if task["state"] in LEASED:
        if holder != task["lease"]["holder"]:
            raise ContractError("only the lease holder moves a leased task")
        if stale(task, now_ms):
            raise ContractError("the lease has expired; expire the task before moving it")
    result = copy.deepcopy(task)
    result.pop("lease", None)
    if to_state == "claimed":
        missing = sorted(set(task["dependencies"]) - set(done))
        if missing:
            raise ContractError(f"dependencies not completed: {missing}")
        holder = _call(_store._slug, holder)
        lease_ms = _integer(lease_ms, "lease", 1, MAX_LEASE_MS)
        result["fencingToken"] = task["fencingToken"] + 1
        result["lease"] = {"holder": holder, "expiresAt": now_ms + lease_ms}
    elif to_state in LEASED:
        result["lease"] = dict(task["lease"])
    if to_state == "retry_wait":
        if task["attempt"] + 1 >= task["maxAttempts"]:
            raise ContractError("no attempts left: fail the task instead")
        result["attempt"] = task["attempt"] + 1
    if evidence is not None:
        if to_state not in ("running", "verifying", "completed", "blocked", "failed"):
            raise ContractError("evidence is recorded while an attempt runs, verifies or ends")
        result["evidence"] = _evidence(evidence)
    if to_state in ("queued", "claimed", "retry_wait"):
        result["evidence"] = []
    if to_state == "completed" and not result["evidence"]:
        raise ContractError("completion needs evidence receipts")
    result["state"] = to_state
    return validate_task(result)


def renew(record, *, token, now_ms, holder, lease_ms):
    """Extend an unexpired lease held by `holder`, never shortening it; the token stays the same."""
    task = validate_task(record)
    now_ms = _integer(now_ms, "now", 0, 2**53 - 1)
    if task["state"] not in LEASED:
        raise ContractError("only a leased task is renewed")
    if type(token) is not int or token != task["fencingToken"] or holder != task["lease"]["holder"]:
        raise ContractError("only the current holder with the current token renews")
    if stale(task, now_ms):
        raise ContractError("the lease has expired")
    result = copy.deepcopy(task)
    # Codex review of 09c9e17: a renewal with a short lease moved the expiry earlier, so a live lease
    # went stale before the time its holder had been given. A renewal never shortens a lease.
    result["lease"]["expiresAt"] = max(task["lease"]["expiresAt"], now_ms + _integer(lease_ms, "lease", 1, MAX_LEASE_MS))
    return validate_task(result)


def expire(record, *, now_ms):
    """Take a stale lease away: retry while attempts remain, else fail. Issues a new token.

    Returns the record unchanged when its lease is still live or it holds none.
    """
    task = validate_task(record)
    if not stale(task, now_ms):
        return task
    result = copy.deepcopy(task)
    result.pop("lease")
    result["fencingToken"] = task["fencingToken"] + 1
    if task["attempt"] + 1 < task["maxAttempts"]:
        result["state"] = "retry_wait"
        result["attempt"] = task["attempt"] + 1
        result["evidence"] = []
    else:
        result["state"] = "failed"
    return validate_task(result)


def _fold(path):
    """One spelling per file on case- or normalisation-insensitive file systems (APFS, NTFS)."""
    return pathlib.PurePosixPath(unicodedata.normalize("NFC", path).casefold())


_SEPARATOR = "\x00\x00"


def _key(path):
    """A folded path as a string that sorts each path just before everything beneath it.

    Parts are joined by two NULs and a NUL inside a part becomes NUL + 1, so the
    separator sorts below anything else that can follow a part. A relative path hangs
    below `.`, as `PurePosixPath.parents` has it; only a root part holds a slash.
    """
    folded = _fold(path)
    parts = folded.parts if folded.is_absolute() else (".", *folded.parts)
    return _SEPARATOR.join(part.replace("\x00", "\x00\x01") for part in parts)


class Overlaps:
    """Which of several file scopes overlap, computed in one sorted sweep.

    Two scopes overlap when a path of one equals a path of the other or one of its
    parents, either way round, compared as `_fold` spells them; scopes in different
    groups never overlap. `overlaps(i, j)` answers for scopes i and j.

    Verification of 5ab95bb: the scopes used to keep every parent of every path as a
    separate string, so memory grew with the depth of each path (a plan of 1024 tasks
    with 200 deep paths each needed gigabytes). Sorted, each path comes just before the
    paths beneath it, so one pass with a stack of the current path's ancestors finds,
    for every path, the scopes that hold the path or one of its parents. The scopes are
    kept as bit masks of their positions; memory is one key per path.
    """

    __slots__ = ("_below",)

    def __init__(self, scopes, groups=None):
        groups = [None] * len(scopes) if groups is None else list(groups)
        if len(groups) != len(scopes):
            raise ValueError("one group per scope")
        entries = {}
        for index, paths in enumerate(scopes):
            entries.setdefault(groups[index], []).extend((_key(path), index) for path in paths)
        # _below[i] has bit j when scope j holds a path of scope i or one of its parents.
        self._below = [0] * len(scopes)
        for group in entries.values():
            group.sort()
            stack = []  # [key, scopes holding that key or one of its parents]
            for key, index in group:
                while stack and key != stack[-1][0] and not key.startswith(stack[-1][0] + _SEPARATOR):
                    stack.pop()
                if stack and stack[-1][0] == key:
                    self._below[index] |= stack[-1][1]
                    stack[-1][1] |= 1 << index
                else:
                    held = stack[-1][1] if stack else 0
                    self._below[index] |= held
                    stack.append([key, held | 1 << index])

    def __call__(self, left, right):
        return left != right and bool((self._below[left] >> right | self._below[right] >> left) & 1)


def _overlap(left, right):
    return Overlaps([left, right])(0, 1)


def validate_graph(records):
    """Check a set of tasks as one plan.

    Returns `{"order": [...], "conflicts": [[a, b], ...]}`: a topological order
    (ties broken by task id) and the pairs that must never run at the same time:
    tasks in one repository whose file scopes overlap (compared without case or
    Unicode-form differences) or that share a branch, and tasks that share a
    worktree. One worktree holds one checkout, and the coordination store lets
    one active task own a branch. Raises on duplicate ids, unknown dependencies
    or a cycle.
    """
    if not isinstance(records, list) or not records or len(records) > MAX_TASKS:
        raise ContractError(f"a plan needs 1 to {MAX_TASKS} tasks")
    tasks = [validate_task(record) for record in records]
    by_id = {}
    for task in tasks:
        if task["taskId"] in by_id:
            raise ContractError(f"duplicate task id {task['taskId']}")
        by_id[task["taskId"]] = task
    for task in tasks:
        unknown = [dep for dep in task["dependencies"] if dep not in by_id]
        if unknown:
            raise ContractError(f"{task['taskId']} depends on unknown tasks {unknown}")
    indegree = {task_id: len(task["dependencies"]) for task_id, task in by_id.items()}
    children = {task_id: [] for task_id in by_id}
    for task in tasks:
        for dep in task["dependencies"]:
            children[dep].append(task["taskId"])
    ready = sorted(task_id for task_id, count in indegree.items() if count == 0)
    order = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        for child in sorted(children[current]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
        ready.sort()
    if len(order) != len(tasks):
        cycle = sorted(task_id for task_id, count in indegree.items() if count > 0)
        raise ContractError(f"dependency cycle among {cycle}")
    ids = sorted(by_id)
    repositories = [by_id[task_id]["repository"].lower() for task_id in ids]
    branches = [by_id[task_id]["branch"] for task_id in ids]
    worktrees = [_fold(by_id[task_id]["worktree"]) for task_id in ids]
    overlaps = Overlaps([by_id[task_id]["allowedPaths"] for task_id in ids], repositories)
    conflicts = []
    for left in range(len(ids)):
        for right in range(left + 1, len(ids)):
            if (repositories[left] == repositories[right] and (branches[left] == branches[right] or overlaps(left, right))) \
                    or worktrees[left] == worktrees[right]:
                conflicts.append([ids[left], ids[right]])
    return {"order": order, "conflicts": conflicts}
