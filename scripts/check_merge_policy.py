"""Check that GitHub's effective main rules match GAIE's merge checks."""

import argparse
import json
import os
import re
from urllib.error import URLError

from scripts.verify_release import WORKFLOWS, github_json


GITHUB_ACTIONS_APP = 15368
REQUIRED_JOBS = set().union(*WORKFLOWS.values(), {"Check exclusive component ownership"})
PREVIEW_ENVIRONMENT = "Preview – gaie-hub-preview"


def policy_problems(rules):
    by_type = {}
    for rule in rules:
        by_type.setdefault(rule["type"], []).append(rule.get("parameters", {}))

    status_rules = by_type.get("required_status_checks", [])
    checks = [check for rule in status_rules for check in rule["required_status_checks"]]
    actions_jobs = {check["context"] for check in checks
                    if check.get("integration_id") == GITHUB_ACTIONS_APP}
    problems = [f"Require GitHub Actions check: {name}"
                for name in sorted(REQUIRED_JOBS - actions_jobs)]
    if any(check["context"] == "motion in firefox" for check in checks):
        problems.append("Remove the stale requirement: motion in firefox")
    if not any(rule.get("strict_required_status_checks_policy") for rule in status_rules):
        problems.append("Require branches to be up to date with main before merge")

    environments = {environment for rule in by_type.get("required_deployments", [])
                    for environment in rule["required_deployment_environments"]}
    if PREVIEW_ENVIRONMENT not in environments:
        problems.append(f"Require a successful {PREVIEW_ENVIRONMENT} deployment before merge")
    if "Preview" in environments:
        problems.append("Remove the stale deployment requirement: Preview")
    if "Production" in environments:
        problems.append("Verify Production after merge, on the deployed main commit")

    if "required_signatures" in by_type:
        problems.append("Allow unsigned commits")
    for rule_type in ("deletion", "non_fast_forward", "pull_request"):
        if rule_type not in by_type:
            problems.append(f"Restore branch protection: {rule_type}")
    if "update" in by_type:
        problems.append("Allow rule-compliant pull request merges without administrative bypass")
    if not any(tool["tool"] == "CodeQL" and tool.get("alerts_threshold") == "all"
               and tool.get("security_alerts_threshold") == "all"
               for rule in by_type.get("code_scanning", [])
               for tool in rule["code_scanning_tools"]):
        problems.append("Require CodeQL for all configured alert severities")
    if not any(rule.get("severity") == "all" for rule in by_type.get("code_quality", [])):
        problems.append("Restore the required Code Quality analysis")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repository):
        parser.error("invalid GitHub repository")
    try:
        rules = github_json(f"/repos/{args.repository}/rules/branches/main", os.environ.get("GH_TOKEN"))
        problems = policy_problems(rules)
    except (URLError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "unverified", "error": str(error)}))
        return 2
    print(json.dumps({"status": "drift" if problems else "aligned",
                      "scope": "effective main rule parameters", "problems": problems}, indent=2))
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
