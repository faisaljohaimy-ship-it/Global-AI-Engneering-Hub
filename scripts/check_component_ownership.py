"""Check a PR diff against the component ownership policy in its trusted base."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
# Isolated mode omits the checkout. Add only the verified base checkout for the SDK.
sys.path.insert(0, str(ROOT / "sdk"))
from engineering_sdk import git

POLICY = ROOT / "governance/policies/component-ownership.json"

# A delegated recovery cannot change the controls that admit or constrain agents,
# even if an exact-head grant or a stale policy lists those paths as approved.
NONDELEGABLE_ADMISSION_PATHS = frozenset({
    "governance/policies/agent-team.json",
    "engineering_os/agent_team.py",
    "governance/agent-roles.json",
    "tests/test_agent_team.py",
    # Adjacent files take precedence in agent_team._first() in vendored mode.
    "engineering_os/agent-team.json",
    "engineering_os/agent-roles.json",
})


# The offline exception is not a general governance, CI, or security migration.
# Keep entire gate-bearing trees out of a grant, including future gate files.
NONDELEGABLE_GATE_PREFIXES = (
    ".github/", "governance/", "scripts/", "sdk/", "tests/",
    "engineering_os/", "hooks/", ".agents/", ".claude/", ".codex/",
    ".claude-plugin/", "plugins/", "activation/", "catalog/", "prompts/",
)
NONDELEGABLE_GATE_PATHS = frozenset({
    "AGENTS.md", "CLAUDE.md", "SECURITY.md", ".mcp.json",
    "integrations/context7/guard.py", "integrations/context7/probe.py",
    "integrations/context7/mcp.json", "integrations/context7/reviewed-surface.json",
})


def git_diff(base, head, *options, paths=()):
    return git(
        ROOT, "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv",
        "--no-renames", *options, f"{base}...{head}", "--", *paths,
    )


def violations(policy, base, head):
    paths = git_diff(base, head, "--name-only", "-z").split("\0")
    protected = {
        path for path in paths
        if path in NONDELEGABLE_ADMISSION_PATHS
        or path in policy["protected_governance_paths"]
        or any(marker in path.casefold() for marker in policy["protected_path_markers"])
    }
    shared = [
        path for path in paths
        if path in policy["shared_paths"] or path.startswith(tuple(policy["shared_path_prefixes"]))
    ]
    for path in shared:
        if path in protected:
            continue
        patch = git_diff(base, head, "--text", "--unified=0", paths=(path,))
        in_hunk = False
        for line in patch.split("\n"):
            if line.startswith("@@ "):
                in_hunk = True
            elif in_hunk and line.startswith(("+", "-")):
                if any(marker in line.casefold() for marker in policy["shared_change_markers"]):
                    protected.add(path)
                    break
    return sorted(protected)



def reviewed_assignment_allows(policy, args, *, now=None):
    """Validate an exact-head acceptance grant from the trusted base.

    Approval identity and provenance must be checked by the independent
    receiving reviewer. This offline gate does not authenticate actors or
    authorize runtime/network access.
    """
    if args.head_repository != args.base_repository:
        return False
    grants = policy.get("reviewed_assignments", [])
    if not isinstance(grants, list) or not grants:
        return False
    changed = {p for p in git_diff(args.base, args.head, "--name-only", "-z").split("\0") if p}
    excluded = (NONDELEGABLE_ADMISSION_PATHS | NONDELEGABLE_GATE_PATHS
                | set(policy["protected_governance_paths"]))
    if not changed or changed.intersection(excluded) or any(
        path.startswith(NONDELEGABLE_GATE_PREFIXES) for path in changed
    ):
        return False
    # Exact-head approval is not sufficient by itself. The trusted base must
    # separately enumerate the eligible leaf paths; absent/empty means deny.
    eligible = policy.get("eligible_offline_recovery_paths", [])
    if (not isinstance(eligible, list)
            or not all(isinstance(p, str) and p for p in eligible)
            or len(set(eligible)) != len(eligible)
            or not changed.issubset(set(eligible))):
        return False
    merge_base = git(ROOT, "merge-base", args.base, args.head).strip()
    current = now if now is not None else datetime.now(timezone.utc)
    fields = {
        "status", "scope", "repository", "head_ref", "head_sha",
        "merge_base_sha", "assignee_engine", "approved_paths",
        "owner_approval_ref", "independent_review_ref", "issued_at",
        "expires_at", "revoked",
    }
    for grant in grants:
        if not isinstance(grant, dict) or set(grant) != fields:
            continue
        if (
            grant["status"] != "APPROVED"
            or grant["scope"] != "OFFLINE_RECOVERY"
            or grant["repository"] != args.base_repository
            or grant["head_ref"] != args.head_ref
            or grant["head_sha"] != args.head
            or grant["merge_base_sha"] != merge_base
            or grant["assignee_engine"] not in ("ChatGPT", "Codex", "Claude Code")
            or grant["revoked"] is not False
        ):
            continue
        paths = grant["approved_paths"]
        if (
            not isinstance(paths, list)
            or not all(isinstance(p, str) and p for p in paths)
            or len(paths) != len(set(paths))
            or set(paths) != changed
        ):
            continue
        owner, reviewer = grant["owner_approval_ref"], grant["independent_review_ref"]
        if not all(isinstance(x, str) and x.strip() for x in (owner, reviewer)) or owner == reviewer:
            continue
        try:
            issued, expires = (
                datetime.fromisoformat(grant[key]) for key in ("issued_at", "expires_at")
            )
            if any(t.tzinfo is None or t.utcoffset() != timedelta(0) for t in (issued, expires)):
                continue
            if not issued <= current < expires or expires - issued > timedelta(days=7):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        return True
    return False


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", required=True)
    cli.add_argument("--head", required=True)
    cli.add_argument("--base-repository", required=True)
    cli.add_argument("--head-repository", required=True)
    cli.add_argument("--head-ref", required=True)
    args = cli.parse_args()

    if any(not re.fullmatch(r"[a-f0-9]{40}", ref) for ref in (args.base, args.head)):
        cli.error("expected exact base and head commit SHAs")

    policy = json.loads(POLICY.read_text(encoding="utf-8"))["components"]["Context7"]
    if policy["task_status"] != "LOCKED":
        cli.error("this gate requires the approved locked policy")
    if (
        args.head_repository == args.base_repository
        and args.head_ref.startswith(policy["authorized_same_repository_head_prefix"])
    ):
        print("Allowed Claude Code branch namespace. Repository review gates still apply.")
        return 0

    blocked = violations(policy, args.base, args.head)
    if blocked:
        if reviewed_assignment_allows(policy, args):
            print("Exact-head offline recovery assignment matches trusted policy. Independent review still required.")
            return 0
        for path in blocked:
            print(f"Exclusive component ownership blocks {path!r}")
        return 1
    print("Exclusive component ownership check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
