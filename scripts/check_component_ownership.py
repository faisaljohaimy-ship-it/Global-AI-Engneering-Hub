"""Check a PR diff against the component ownership policy in its trusted base."""

import argparse
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "governance/policies/component-ownership.json"


def git_diff(base, head, *options):
    return subprocess.check_output(
        [
            "git", "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
            *options, f"{base}...{head}", "--",
        ],
        cwd=ROOT,
    )


def violations(policy, base, head):
    paths = git_diff(base, head, "--name-only", "-z").decode(
        "utf-8", errors="surrogateescape"
    ).split("\0")
    protected = {
        path for path in paths
        if path in policy["protected_governance_paths"]
        or any(marker in path.casefold() for marker in policy["protected_path_markers"])
    }
    shared = [
        path for path in paths
        if path in policy["shared_paths"] or path.startswith(tuple(policy["shared_path_prefixes"]))
    ]
    for path in shared:
        if path in protected:
            continue
        patch = subprocess.check_output(
            [
                "git", "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv",
                "--no-renames", "--text", "--unified=0", f"{base}...{head}", "--", path,
            ],
            cwd=ROOT,
        ).decode("utf-8", errors="surrogateescape")
        in_hunk = False
        for line in patch.split("\n"):
            if line.startswith("@@ "):
                in_hunk = True
            elif in_hunk and line.startswith(("+", "-")):
                if any(marker in line.casefold() for marker in policy["shared_change_markers"]):
                    protected.add(path)
                    break
    return sorted(protected)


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
        for path in blocked:
            print(f"Exclusive component ownership blocks {path!r}")
        return 1
    print("Exclusive component ownership check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
