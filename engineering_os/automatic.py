"""Scoped automatic engineering activation for local development hosts.

SPDX-License-Identifier: MIT
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from . import gaie_inventory, gaie_memory, gaie_router, orchestration, workspace_policy
from .skill_fabric import reuse_policy

ROOT = Path(__file__).resolve().parents[1]
CURRENT = (
    "this repository", "this repo", "the repository", "this project", "the current project",
    "the current checkout", "here", "هذا المستودع", "المستودع الحالي", "هذا المشروع", "المشروع الحالي", "هنا",
)
COMPOUND_SCOPE = frozenset({"and", "or", "و", "او", "ومشروع", "والمشروع", "ومستودع", "والمستودع"})
SAFE_ID = re.compile(r"[a-z][a-z0-9-]{0,79}")
SAFE_HEAD = re.compile(r"[0-9a-f]{40,64}")
SAFE_CAPABILITY = re.compile(r"[a-z][a-z0-9.-]{0,79}")
_START_GUIDANCE = (
    "use the automatically selected scoped route when present. "
    "Treat route metadata as planning guidance, respect the host and repository permissions, and report "
    "observed execution evidence. Read only the selected skill before loading supporting material."
)
START_CONTEXT = "For ordinary engineering requests, " + _START_GUIDANCE
STARTUP_CONTEXT = "F1 startup. For engineering work, " + _START_GUIDANCE
AUTOMATIC_OWNER = {"id": "automatic-inventory", "role": "orchestrator", "engine": "codex"}
AUTOMATIC_WORKER = {"id": "automatic-inventory-worker", "role": "research", "engine": "codex"}


def _record(status, *, intent=None, path="none", context="", **details):
    return {"schema_version": 1, "status": status, "intent": intent, "path": path, "context": context,
            **details}


def _clarify(intent=None):
    return _record("needs-clarification", intent=intent,
                   context="Confirm the intended registered project and an authorized local checkout before proceeding.")


def _current_checkout(cwd):
    cwd = Path(cwd).resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError("Current workspace is unavailable")
    root = Path(workspace_policy._git(cwd, "rev-parse", "--show-toplevel").strip()).resolve()
    if cwd != root and root not in cwd.parents:
        raise ValueError("Git did not identify the current checkout")
    urls = workspace_policy._lines(workspace_policy._git(root, "config", "--local", "--get-all", "remote.origin.url",
                                                        absent=True))
    if len(urls) != 1:
        raise ValueError("Current checkout must have one registered origin")
    slug = gaie_router.remote_slug(urls[0])
    if not slug:
        raise ValueError("Current checkout origin is unrecognized")
    return root, cwd, slug


def _points_here(text):
    normalized = " " + " ".join(gaie_router.normalize(text)) + " "
    return any(" " + " ".join(gaie_router.normalize(word)) + " " in normalized for word in CURRENT)


def _plain_audit(text, project, rules):
    """Only an exact, unqualified local audit may scan the full registered scope."""
    words = gaie_router.normalize(text)
    if words and words[0] in {"please", "رجاء"}:
        words = words[1:]
    if len(words) < 2 or [words[0]] not in [gaie_router.normalize(verb) for verb in rules["verbs"]["audit"]]:
        return False
    subjects = {tuple(gaie_router.normalize(phrase)) for phrase in CURRENT}
    subjects.update(tuple(key) for key in project["_keys"])
    return tuple(words[1:]) in subjects


def _registered(root, current, slug, environ):
    candidates = []
    for row in gaie_router.projects(environ).values():
        if not row.get("repository") or gaie_router.remote_slug(row["repository"]) != slug:
            continue
        scope = workspace_policy._registry_scope(root, row.get("path"))
        if (current == scope or scope in current.parents) and SAFE_ID.fullmatch(row["id"]):
            candidates.append((row, scope))
    return candidates


def _has_separate_scope(root, scope, slug, project_id, environ):
    for row in gaie_router.projects(environ).values():
        if (row["id"] == project_id or not row.get("path") or not row.get("repository")
                or gaie_router.remote_slug(row["repository"]) != slug):
            continue
        if scope in workspace_policy._registry_scope(root, row["path"]).parents:
            return True
    return False


def is_registered_checkout(cwd, *, environ=None):
    try:
        return len(_registered(*_current_checkout(cwd), environ)) == 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return False


def is_hub_parent(cwd, hub_root, *, environ=None):
    """Accept only the direct non-repository parent of the pinned registered Hub."""
    env = os.environ if environ is None else environ
    if (hub_root is None or cwd != hub_root.parent or cwd == hub_root
            or env.get("GAIE_AUTOMATIC_HUB_ROOT") != str(hub_root)):
        return False
    try:
        if any(workspace_policy._git_checkout_marker(d) or workspace_policy._bare_repository(d)
               for d in (cwd, *cwd.parents)):
            return False
        root, current, slug = _current_checkout(hub_root)
        if root != hub_root or slug != "faisaljohaimy-ship-it/global-ai-engneering-hub":
            return False
        if workspace_policy._git(root, "rev-parse", "--verify", "HEAD").strip() != env.get("GAIE_AUTOMATIC_HUB_REVISION"):
            return False
        matches = _registered(root, current, slug, env)
        return len(matches) == 1 and matches[0][0]["id"] == "gaie-hub"
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return False


def _admission(plan):
    """Report the policy's available limits without starting or counting host agents."""
    from . import agent_team

    intent = plan["intent"]
    if intent not in {"build", "upgrade"}:
        return {"standing_team": False}
    team = agent_team.team_for(intent)
    return {"standing_team": True, "role_count": len(team["roles"]),
            "effective": team["concurrency"]["effective"],
            "policy_version": team["policy_version"]}


def _capabilities(plan):
    return [item for item in plan.get("capabilities", [])
            if isinstance(item, str) and SAFE_CAPABILITY.fullmatch(item)][:8]


def _remember(project, metrics, evidence, environ):
    """Checkpoint the receipt in the existing project memory and advisory task journal."""
    receipt = [{"kind": evidence["kind"], "sha256": evidence["sha256"]}]
    memory = gaie_memory.Memory(project, environ=environ)
    journal = orchestration.TaskStore(memory.home / "automatic" / "tasks" / project)
    task_id = "inventory-" + evidence["sha256"]
    snapshot = journal.snapshot()
    task = snapshot["tasks"].get(task_id)
    if task is None:
        task = journal.create_task(
            {"id": task_id, "project": project, "branch": "codex/automatic-inventory-" + evidence["sha256"],
             "paths": ["inventory-receipt.json"], "title": "Record automatic static inventory",
             "priority": 1, "role": "research", "engine": "codex"},
            AUTOMATIC_OWNER, snapshot["revision"],
        )
    if (task["status"] == "failed" or (task["status"] == "active"
            and task["owner"] == AUTOMATIC_WORKER and task["lease"]["expires_at"] <= time.time())):
        task = journal.recover(task_id, AUTOMATIC_OWNER, task["version"], receipt)
    if task["status"] not in {"pending", "review", "done"}:
        return {"memory_status": "busy", "task_status": task["status"]}
    if task["status"] == "pending":
        task = journal.claim(task_id, AUTOMATIC_WORKER, task["version"], ttl=60)
    saved = memory.add("test-result", "Automatic static inventory", json.dumps(metrics, sort_keys=True),
                       tags=("automatic-activation",), evidence=receipt, engine="codex")
    if task["status"] == "active":
        task = journal.submit(task_id, AUTOMATIC_WORKER, task["version"], task["lease"]["id"], receipt)
    return {"memory_id": saved["id"], "memory_status": saved["status"], "task_status": task["status"]}


def _audit(root, scope, project, environ):
    report = gaie_inventory.inventory(scope, isolate_checkouts=True)
    signals = report["signals"]
    head = workspace_policy._git(root, "rev-parse", "--verify", "HEAD").strip()
    if not SAFE_HEAD.fullmatch(head):
        raise ValueError("Invalid checkout revision")
    metrics = {"head": head, "files_scanned": report["files_scanned"], "truncated": report["truncated"],
               "has_tests": signals["has_tests"], "has_ci": signals["has_ci"]}
    evidence = {"kind": "static-inventory", "sha256": orchestration.sha(metrics), "metrics": metrics,
                "phase": "OPERATIONAL"}
    if environ.get("GAIE_AUTOMATIC_RECORD") == "1" and environ.get("GAIE_HOME"):
        # The existing project memory enforces owner-only state, project IDs and deduplication.
        try:
            evidence.update(_remember(project, metrics, evidence, environ))
        except (OSError, ValueError):
            evidence["memory_status"] = "unavailable"
    return evidence


@reuse_policy()
def classify(prompt, cwd, *, environ=None, hub_root=None):
    """Return bounded instructions and optional local evidence for an ordinary engineering prompt."""
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > gaie_router.MAX_TEXT:
        return _record("ignored")
    environ = os.environ if environ is None else environ
    try:
        rules = gaie_router.policy()
        verbs, _, _, everything, _, unclear = gaie_router.classify(prompt, rules)
        if not verbs:
            return _record("ignored")
        if everything or unclear:
            return _clarify()
        plan = gaie_router.route(prompt, environ=environ)
        checkout_prefix = ""
        if is_hub_parent(cwd, hub_root, environ=environ):
            # The parent is never itself a target. Require an explicit, single Hub audit.
            if (plan.get("status") != "routed" or plan.get("intent") != "audit"
                    or plan.get("project") != "gaie-hub" or len(plan.get("targets", [])) != 1):
                return _clarify(plan.get("intent"))
            # The hook cannot change the host cwd. Emit only a safe relative component.
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", hub_root.name):
                return _clarify("audit")
            checkout_prefix = f"./{hub_root.name}/"
            cwd = hub_root
        if plan.get("status") == "routed" and plan["intent"] == "build":
            # New-project creation still requires a verified, isolated build workspace.
            plan = gaie_router.route(prompt, environ=environ, workspace_path=cwd)
            return _host_route(plan)
        root, current, slug = _current_checkout(cwd)
        candidates = _registered(root, current, slug, environ)
        if plan.get("status") == "routed":
            candidates = [(row, scope) for row, scope in candidates if row["id"] == plan.get("project")]
        if len(candidates) != 1:
            return _clarify(plan.get("intent"))
        project, scope = candidates[0]
        route_input = prompt
        if plan.get("status") != "routed":
            if (not _points_here(prompt) or "known_projects" not in plan or plan.get("suggestions")
                    or len(prompt) + len(project["id"]) + 2 > gaie_router.MAX_TEXT):
                return _clarify(plan.get("intent"))
            route_input = f"{prompt.rstrip()} {project['id']}"
        plan = gaie_router.route(route_input, environ=environ, workspace_path=root)
        if plan.get("status") != "routed" or plan.get("project") != project["id"]:
            return _clarify(plan.get("intent"))
        if plan["intent"] == "audit" and not plan["blockers"] and "gaie.inventory" in _capabilities(plan):
            if COMPOUND_SCOPE.intersection(gaie_router.normalize(prompt)):
                return _clarify("audit")
            if not _plain_audit(prompt, project, rules):
                return _host_route(plan, prompt=prompt, checkout_prefix=checkout_prefix)
            if _has_separate_scope(root, scope, slug, project["id"], environ):
                return _clarify("audit")
            if not hasattr(os, "fwalk") or not hasattr(os, "O_NOFOLLOW"):
                return _record("routed", intent="audit", path="approval-required",
                               skill="gaie-audit", context="gaie-audit selected. Safe inventory requires Linux or WSL. "
                                       "No files were inventoried and no execution permission was granted.")
            evidence = _audit(root, scope, project["id"], environ)
            metrics = evidence["metrics"]
            return _record(
                "routed", intent="audit", path="local-read-only", skill="gaie-audit",
                capabilities=["gaie.inventory"], evidence=evidence,
                context=(_checkout_note(checkout_prefix) + f"Local static inventory ran for the current registered checkout. "
                         f"Files observed: {metrics['files_scanned']}. Tests present: {metrics['has_tests']}. "
                         f"CI present: {metrics['has_ci']}. Evidence SHA-256: {evidence['sha256']}. "
                         f"Report these as static observations. For deeper review, start with {checkout_prefix}skills/gaie-audit/SKILL.md."),
            )
        return _host_route(plan, checkout_prefix=checkout_prefix)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # Refusals can contain paths and supplied text. Hook output must never repeat them.
        return _record("unavailable", context="Automatic routing could not verify this workspace. Use the normal host authorization flow.")


def _checkout_note(prefix):
    return f"Verified Hub checkout: {prefix} " if prefix else ""


def _host_route(plan, *, prompt=None, checkout_prefix=""):
    from .skill_fabric import instructions_available

    intent, skill = plan.get("intent"), plan.get("skill")
    if not isinstance(skill, str) or not SAFE_ID.fullmatch(skill) or not instructions_available(skill):
        return _clarify(intent)
    if plan.get("status") != "routed" or plan.get("blockers") or intent == "release":
        return _record("routed", intent=intent, path="approval-required", capabilities=_capabilities(plan),
                       context="The route requires a verified workspace or separate authorization before execution.")
    capabilities = _capabilities(plan)
    if intent == "audit" and prompt is not None:
        from .on_demand import AmbiguousMatch
        from .skill_fabric import on_demand_skill

        try:
            selected = on_demand_skill(gaie_router.normalize(prompt), intent)
        except AmbiguousMatch:
            return _record("needs-clarification", intent=intent,
                           context="Choose one scoped audit before reading a skill or using a tool.")
        if selected:
            skill = selected["id"]
            capabilities = [selected["local_tool"]] if "local_tool" in selected else []
            tool_context = f" Scoped local tool: {capabilities[0]}." if capabilities else ""
            return _record(
                "routed", intent=intent, path="host-governed", skill=skill, capabilities=capabilities,
                staffing=_admission(plan),
                context=(_checkout_note(checkout_prefix) + f"Read only {checkout_prefix}skills/{skill}/SKILL.md for this scoped audit.{tool_context} "
                         "Stay within the verified checkout and report the evidence. This route grants no additional permissions."),
            )
    return _record(
        "routed", intent=intent, path="host-governed", skill=skill, capabilities=capabilities, staffing=_admission(plan),
        context=(_checkout_note(checkout_prefix) + f"Scoped engineering intent: {intent}. Select only {checkout_prefix}skills/{skill}/SKILL.md as the initial "
                 f"instructions. Reviewed route capabilities: {', '.join(capabilities)}. "
                 "Before a side effect verify the workspace and existing host grant. "
                 "Use the project-scoped task and memory stores and apply agent-team admission against actual "
                 "running workers. Record observed tests and evidence. A route supplies no execution authorization."),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cwd", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    # Keep user prompt text out of command lines and logs.
    prompt = sys.stdin.read(gaie_router.MAX_TEXT + 1)
    print(json.dumps(classify(prompt, args.cwd), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
