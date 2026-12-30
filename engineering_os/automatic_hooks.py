"""Native Codex lifecycle adapter for the local automatic router."""

import json
import pathlib
import sys

from . import automatic


MAX_EVENT_BYTES = 128 * 1024
MAX_CONTEXT_BYTES = 4096
HUB_ROOT = pathlib.Path(__file__).resolve().parents[1]
RESUME_CONTEXT = (
    "F1 resume. Reuse verified progress only. Recheck scope and permissions. "
    "Route the next engineering request normally."
)


def context_from_event(event, *, environ=None, hub_root=HUB_ROOT):
    if not isinstance(event, dict) or event.get("agent_id") is not None:
        return None
    event_name = event.get("hook_event_name")
    cwd = event.get("cwd")
    if event_name not in ("SessionStart", "UserPromptSubmit") or not isinstance(cwd, str):
        return None
    workspace = pathlib.Path(cwd)
    if not workspace.is_absolute():
        return None
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir():
        return None

    if event_name == "SessionStart":
        if not (workspace.is_relative_to(hub_root) or automatic.is_registered_checkout(workspace, environ=environ)
                or automatic.is_hub_parent(workspace, hub_root, environ=environ)):
            return None
        # A SessionStart alone does not identify the lifecycle source.
        source = event.get("source")
        if source == "startup":
            context = automatic.STARTUP_CONTEXT
        elif source == "resume":
            context = RESUME_CONTEXT
        else:
            context = automatic.START_CONTEXT
    else:
        prompt = event.get("prompt")
        if not isinstance(prompt, str):
            return None
        result = automatic.classify(prompt, workspace, environ=environ, hub_root=hub_root)
        context = result.get("context")

    if not isinstance(context, str) or not context or len(context.encode("utf-8")) > MAX_CONTEXT_BYTES:
        return None
    return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": context}}


def main(*, hub_root=HUB_ROOT):
    try:
        payload = sys.stdin.buffer.read(MAX_EVENT_BYTES + 1)
        if len(payload) > MAX_EVENT_BYTES:
            return
        output = context_from_event(json.loads(payload), hub_root=hub_root)
        if output:
            print(json.dumps(output, ensure_ascii=True))
    except Exception:
        # Hooks are advisory. A failed read or route must leave the user's turn usable.
        return


if __name__ == "__main__":
    main()
