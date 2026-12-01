import unittest

from scripts.check_merge_policy import GITHUB_ACTIONS_APP, REQUIRED_JOBS, policy_problems


class MergePolicyTests(unittest.TestCase):
    def setUp(self):
        self.checks = [{"context": name, "integration_id": GITHUB_ACTIONS_APP}
                       for name in sorted(REQUIRED_JOBS)]
        self.environments = ["Preview"]
        self.rules = [
            {"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "pull_request"},
            {"type": "required_signatures"},
            {"type": "required_status_checks", "parameters": {
                "required_status_checks": self.checks, "strict_required_status_checks_policy": True}},
            {"type": "required_deployments", "parameters": {"required_deployment_environments": self.environments}},
            {"type": "code_scanning", "parameters": {"code_scanning_tools": [
                {"tool": "CodeQL", "alerts_threshold": "all", "security_alerts_threshold": "all"}]}},
            {"type": "code_quality", "parameters": {"severity": "all"}},
        ]

    def test_matches_main_policy(self):
        self.assertEqual(policy_problems(self.rules), [])

    def test_detects_stale_firefox_and_premerge_production(self):
        firefox = next(check for check in self.checks if check["context"] == "Motion Studio in firefox")
        firefox.update(context="motion in firefox", integration_id=None)
        self.environments.append("Production")
        self.assertEqual(policy_problems(self.rules), [
            "Require GitHub Actions check: Motion Studio in firefox",
            "Remove the stale requirement: motion in firefox",
            "Verify Production after merge, on the deployed main commit",
        ])

    def test_a_matching_name_needs_the_github_actions_source(self):
        audit = next(check for check in self.checks if check["context"] == "Audit exact tracked npm locks")
        audit["integration_id"] = None
        self.assertEqual(policy_problems(self.rules), ["Require GitHub Actions check: Audit exact tracked npm locks"])

    def test_detects_a_bypass_only_merge_path(self):
        self.rules.append({"type": "update"})
        self.assertEqual(policy_problems(self.rules), [
            "Allow rule-compliant pull request merges without administrative bypass"])
