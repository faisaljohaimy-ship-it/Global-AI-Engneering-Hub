import unittest

from scripts.check_merge_policy import GITHUB_ACTIONS_APP, REQUIRED_JOBS, policy_problems


class MergePolicyTests(unittest.TestCase):
    def setUp(self):
        self.checks = [{"context": name, "integration_id": GITHUB_ACTIONS_APP}
                       for name in sorted(REQUIRED_JOBS)]
        self.environments = ["Preview – gaie-hub-preview"]
        self.rules = [
            {"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "pull_request"},
            {"type": "required_status_checks", "parameters": {
                "required_status_checks": self.checks, "strict_required_status_checks_policy": True}},
            {"type": "required_deployments", "parameters": {"required_deployment_environments": self.environments}},
            {"type": "code_scanning", "parameters": {"code_scanning_tools": [
                {"tool": "CodeQL", "alerts_threshold": "all", "security_alerts_threshold": "all"}]}},
            {"type": "code_quality", "parameters": {"severity": "all"}},
        ]

    def test_matches_main_policy(self):
        self.assertEqual(len(REQUIRED_JOBS), 11)
        self.assertEqual(policy_problems(self.rules), [])

    def test_mandatory_signing_is_reported_even_if_two_rulesets_require_it(self):
        for count in (1, 2):
            with self.subTest(count=count):
                rules = self.rules + [{"type": "required_signatures"}] * count
                self.assertEqual(policy_problems(rules), ["Allow unsigned commits"])

    def test_other_protections_are_still_required(self):
        for kind in ("deletion", "non_fast_forward", "pull_request"):
            with self.subTest(kind=kind):
                rules = [rule for rule in self.rules if rule["type"] != kind]
                self.assertEqual(policy_problems(rules), [f"Restore branch protection: {kind}"])

    def test_requires_the_actual_hub_preview_environment(self):
        for environments in ([], ["Preview"], ["Preview – unrelated-project"],
                             ["Preview - gaie-hub-preview"], ["preview – gaie-hub-preview"]):
            with self.subTest(environments=environments):
                self.environments[:] = environments
                self.assertIn("Require a successful Preview – gaie-hub-preview deployment before merge",
                              policy_problems(self.rules))

    def test_obsolete_generic_preview_is_not_retained_alongside_the_actual_environment(self):
        self.environments.append("Preview")
        self.assertEqual(policy_problems(self.rules), ["Remove the stale deployment requirement: Preview"])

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
