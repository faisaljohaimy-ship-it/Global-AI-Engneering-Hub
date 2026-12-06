"""F1 route-only test mode for Claude Code.

This file runs only from .claude/f1-route-only/settings.json, which Claude Code never
loads by default. Normal sessions keep the normal F1 flow, including the gaie-audit
review in the gaie-verifier subagent.

prompt  (UserPromptSubmit): route the prompt with the hub's local F1 router, write a
        private receipt that holds the prompt's SHA-256 but never its text, and block
        the prompt. The model never sees it, so no skill, agent, repository or MCP call
        can follow from it.
tool    (PreToolUse): refuse every tool call. This is a second barrier in case a
        prompt ever reaches the model while the mode is loaded.

Any failure exits with status 2, which the host treats as a block. Output never
repeats the prompt.
"""

import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys


SCHEMA = "gaie.f1.route-only.v1"
MODE = "route-only"
MAX_EVENT_BYTES = 128 * 1024
ROOT = pathlib.Path(__file__).resolve().parents[2]
SAFE_ID = re.compile(r"[a-z][a-z0-9-]{0,79}")
SAFE_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,79}")
SAFE_SESSION = re.compile(r"[A-Za-z0-9._-]{1,128}")
REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TOOL_REFUSAL = (
    "F1 route-only test mode: every tool call is refused in this session. The prompt hook "
    "already recorded the route. Do not retry; stop and report the recorded receipt."
)
FAILURE = "F1 route-only: the prompt was stopped because routing or recording failed."


def _router():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from engineering_os import gaie_router
    return gaie_router


def _event():
    data = sys.stdin.buffer.read(MAX_EVENT_BYTES + 1)
    if len(data) > MAX_EVENT_BYTES:
        raise ValueError("hook event too large")
    event = json.loads(data)
    if not isinstance(event, dict):
        raise ValueError("hook event must be a JSON object")
    return event


def _safe(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _revision():
    """HEAD of the checkout that holds this hook, and whether tracked files differ from it."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")

    def git(*args):
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
             "-C", str(ROOT), *args],
            env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=True,
        ).stdout

    try:
        head = git("rev-parse", "--verify", "HEAD").strip()
        dirty = bool(git("status", "--porcelain", "--untracked-files=no").strip())
    except (OSError, subprocess.SubprocessError):
        return None, None
    return _safe(head, REVISION), dirty


def _frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, separator, value = line.partition(":")
        if separator and key.strip() in ("context", "agent"):
            fields[key.strip()] = value.strip().strip("'\"")
    return fields


def _skill(name):
    """Which file the host would load for the selected skill, and the agent it would run in."""
    name = _safe(name, SAFE_ID)
    if name is None:
        return None
    record = {"name": name}
    for key, relative in (("claude_host", f".claude/skills/{name}/SKILL.md"), ("source", f"skills/{name}/SKILL.md")):
        path = ROOT / relative
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            record[key] = {"path": relative, "sha256": hashlib.sha256(data).hexdigest()}
            if key == "claude_host":
                fields = _frontmatter(data.decode("utf-8", "replace"))
                if fields.get("context") == "fork":
                    record["normal_mode_runs_in_agent"] = _safe(fields.get("agent"), SAFE_ID)
    return record


def _route(prompt):
    """Deterministic F1 routing of the prompt. The router's reason is kept only as a digest."""
    router = _router()
    result = {"classification": None, "status": None, "intent": None, "engine": None,
              "skill": None, "project": None, "blockers": None}
    try:
        verbs = router.classify(prompt, router.policy())[0]
        result["classification"] = "engineering" if verbs else "ordinary"
        plan = router.route(prompt)
    except router.RouteError as error:
        result["status"] = "refused"
        result["reason_sha256"] = hashlib.sha256(str(error).encode("utf-8")).hexdigest()
        return result
    result["status"] = _safe(plan.get("status"), SAFE_ID)
    result["intent"] = _safe(plan.get("intent"), SAFE_ID)
    result["engine"] = _safe(plan.get("engine"), SAFE_WORD)
    result["skill"] = _safe(plan.get("skill"), SAFE_ID)
    result["project"] = _safe(plan.get("project"), SAFE_ID)
    blockers = plan.get("blockers")
    result["blockers"] = len(blockers) if isinstance(blockers, list) else None
    if isinstance(plan.get("reason"), str):
        result["reason_sha256"] = hashlib.sha256(plan["reason"].encode("utf-8")).hexdigest()
    return result


def _write_receipt(record):
    home = _router().gaie_home()  # refuses a private home inside any Git work tree
    directory = home / "f1-route-only"
    if directory.is_symlink():
        raise ValueError("receipt directory must not be a symlink")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise ValueError("receipt directory must be private (0700)")
    body = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    stamp = record["recorded_at"].replace("-", "").replace(":", "").replace("+0000", "Z")
    path = directory / f"{stamp}-{digest[:16]}.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({**record, "receipt_sha256": digest}, handle, ensure_ascii=False, sort_keys=True, indent=1)
        handle.write("\n")
    return digest


def _summary(record, digest):
    route, skill = record["route"], record["skill"] or {}
    revision = (record["hub_revision"] or "unknown")[:12]
    if route.get("skill"):
        selected = (f"{route['status']}: skill {route['skill']} (engine {route.get('engine')}, "
                    f"project {route.get('project') or 'none'})")
        if skill.get("normal_mode_runs_in_agent"):
            selected += f"; in normal mode this skill runs in the {skill['normal_mode_runs_in_agent']} subagent"
    else:
        selected = f"{route.get('classification') or 'unclassified'} request, no skill selected ({route.get('status')})"
    return (f"F1 route-only: {selected}. Receipt {digest[:12]} at revision {revision}. "
            "The prompt was stopped before the model; no skill, agent, repository or MCP call runs in this mode. "
            "وضع التوجيه فقط: سُجّل المسار وتوقف الطلب.")


def on_prompt(event):
    if event.get("hook_event_name", "UserPromptSubmit") != "UserPromptSubmit":
        raise ValueError("not a prompt event")
    prompt = event.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("prompt must be text")
    route = _route(prompt)
    revision, dirty = _revision()
    record = {
        "schema": SCHEMA,
        "mode": MODE,
        "host_event": "UserPromptSubmit",
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000"),
        "session": _safe(event.get("session_id"), SAFE_SESSION),
        "hub_revision": revision,
        "hub_tracked_changes": dirty,
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "prompt_chars": len(prompt),
        "route": route,
        "skill": _skill(route["skill"]),
        "action": "block-prompt",
        "mode_permits": {"model_turn": False, "skill": False, "agents": False, "repositories": False, "mcp": False},
    }
    digest = _write_receipt(record)
    reason = _summary(record, digest)
    return {"decision": "block", "reason": reason, "continue": False, "stopReason": reason}


def on_tool():
    try:
        sys.stdin.buffer.read(MAX_EVENT_BYTES + 1)
    except OSError:
        pass
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": TOOL_REFUSAL}}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["prompt"], ["tool"]):
        print("usage: hook.py prompt|tool", file=sys.stderr)
        return 2
    try:
        output = on_tool() if argv[0] == "tool" else on_prompt(_event())
    except Exception:  # fail closed and never repeat the event
        print(TOOL_REFUSAL if argv[0] == "tool" else FAILURE, file=sys.stderr)
        return 2
    print(json.dumps(output, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
