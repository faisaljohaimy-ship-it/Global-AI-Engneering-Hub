"""Offline regression coverage for the repository ownership gate."""

from collections import defaultdict
from contextlib import redirect_stderr, redirect_stdout
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import check_component_ownership as checker


class ComponentOwnershipTests(unittest.TestCase):
    repository = "fixture/workspace"
    policy = {
        "task_status": "LOCKED",
        "authorized_same_repository_head_prefix": "owner/",
        "protected_governance_paths": ["governance/restricted.json"],
        "protected_path_markers": ["reviewed-adapter"],
        "shared_paths": ["settings.json"],
        "shared_path_prefixes": ["shared/"],
        "shared_change_markers": ["strict-doc-lookup"],
        "eligible_offline_recovery_paths": ["addons/Reviewed-Adapter.txt"],
    }

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="gaie-ownership-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.enterContext(patch.object(checker, "ROOT", self.root))
        checker.git(self.root, "init", "--quiet")
        self.write("shared/remove.txt", "strict-doc-lookup\n")
        self.base = self.commit("baseline")

    def write(self, name, content="fixture data\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self, message):
        checker.git(self.root, "add", "--all")
        checker.git(self.root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)
        return checker.git(self.root, "rev-parse", "HEAD").strip()

    def run_gate(self, head, *, head_repository=None, head_ref="untrusted/fixture", policy_file=None, base=None):
        argv = ["check_component_ownership.py", "--base", self.base if base is None else base,
                "--head", head, "--base-repository", self.repository,
                "--head-repository", head_repository or self.repository, "--head-ref", head_ref]
        # Only fixture rules are ever used, regardless of the checker's component key.
        config = {"components": defaultdict(lambda: self.policy)}
        with (
            patch("sys.argv", argv),
            patch.object(checker, "POLICY", policy_file if policy_file is not None else Mock()),
            patch.object(checker, "json", Mock(**{"loads.return_value": config})),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            return checker.main()

    def test_protected_paths_and_added_or_removed_shared_markers_are_blocked(self):
        self.write("governance/restricted.json")
        self.write("addons/Reviewed-Adapter.txt")
        self.write("settings.json", "STRICT-DOC-LOOKUP\n")
        self.write("shared/remove.txt", "public replacement\n")
        self.write("notes/unrelated.txt", "strict-doc-lookup\n")
        head = self.commit("change protected and shared fixture files")

        self.assertEqual(checker.violations(self.policy, self.base, head), [
            "addons/Reviewed-Adapter.txt", "governance/restricted.json", "settings.json", "shared/remove.txt",
        ])

    def test_only_same_repository_authorized_prefix_can_change_protected_paths(self):
        self.write("governance/restricted.json")
        head = self.commit("change protected fixture")
        self.assertEqual(self.run_gate(head, head_ref="owner/fixture"), 0)
        self.assertEqual(self.run_gate(head, head_ref="owner/fixture", head_repository="fork/workspace"), 1)
        self.assertEqual(self.run_gate(head, head_ref="owner-copy/fixture"), 1)

    def test_clean_diff_passes_without_using_authorized_prefix(self):
        self.write("shared/plain.txt", "ordinary revision\n")
        self.write("notes/ordinary.txt")
        head = self.commit("change unprotected fixtures")
        self.assertEqual(self.run_gate(head), 0)

    def test_malformed_revisions_are_rejected_before_loading_the_policy(self):
        for base, head in ((self.base[:7], self.base), (self.base, "g" * 40)):
            with self.subTest(base=base, head=head):
                policy_file = Mock()
                with self.assertRaises(SystemExit) as error:
                    self.run_gate(head, base=base, policy_file=policy_file)
                self.assertEqual(error.exception.code, 2)
                policy_file.read_text.assert_not_called()


    def reviewed_grant(self, head, paths):
        current = datetime.now(timezone.utc)
        return {
            "status": "APPROVED", "scope": "OFFLINE_RECOVERY",
            "repository": self.repository, "head_ref": "recovery/fixture",
            "head_sha": head, "merge_base_sha": self.base,
            "assignee_engine": "Codex", "approved_paths": paths,
            "owner_approval_ref": "fixture-owner-review",
            "independent_review_ref": "fixture-independent-review",
            "issued_at": (current - timedelta(minutes=5)).isoformat(),
            "expires_at": (current + timedelta(hours=1)).isoformat(),
            "revoked": False,
        }

    def test_exact_reviewed_assignment_and_denials(self):
        self.write("addons/Reviewed-Adapter.txt")
        head = self.commit("synthetic recovery")
        grant = self.reviewed_grant(head, ["addons/Reviewed-Adapter.txt"])
        self.policy["reviewed_assignments"] = [grant]
        self.addCleanup(self.policy.pop, "reviewed_assignments", None)
        self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 0)
        self.assertEqual(self.run_gate(head, head_ref="different/fixture"), 1)
        self.assertEqual(self.run_gate(head, head_ref="recovery/fixture", head_repository="fork/workspace"), 1)
        cases = (
            {"head_sha": self.base}, {"merge_base_sha": head},
            {"approved_paths": ["notes/wrong.txt"]},
            {"approved_paths": ["addons/Reviewed-Adapter.txt", "notes/extra.txt"]},
            {"revoked": True}, {"status": "PROPOSED"}, {"scope": "LIVE"},
            {"assignee_engine": "unknown"}, {"independent_review_ref": grant["owner_approval_ref"]},
            {"issued_at": "2020-01-01T00:00:00Z", "expires_at": "2020-01-02T00:00:00Z"},
            {"issued_at": "invalid"}, {"expires_at": "2999-01-01T00:00:00Z"},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                self.policy["reviewed_assignments"] = [{**grant, **changes}]
                self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 1)

    def test_reviewed_assignment_cannot_change_governance(self):
        path = "governance/restricted.json"
        self.write(path)
        head = self.commit("synthetic governance change")
        self.policy["reviewed_assignments"] = [self.reviewed_grant(head, [path])]
        self.addCleanup(self.policy.pop, "reviewed_assignments", None)
        self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 1)


    def test_reviewed_assignment_cannot_change_agent_admission_controls(self):
        recovery = "addons/Reviewed-Adapter.txt"
        self.write(recovery)
        recovery_head = self.commit("authorized recovery fixture")
        self.policy["reviewed_assignments"] = [self.reviewed_grant(recovery_head, [recovery])]
        self.addCleanup(self.policy.pop, "reviewed_assignments", None)
        self.assertEqual(self.run_gate(recovery_head, head_ref="recovery/fixture"), 0)

        # A fixture policy deliberately omits these paths. Even an otherwise
        # exact valid grant cannot delegate changes to its own admission controls.
        for path in (
            "governance/policies/agent-team.json",
            "engineering_os/agent_team.py",
            "governance/agent-roles.json",
            "tests/test_agent_team.py",
            "engineering_os/agent-team.json",
            "engineering_os/agent-roles.json",
        ):
            with self.subTest(path=path):
                checker.git(self.root, "reset", "--hard", recovery_head)
                self.write(path)
                head = self.commit("mixed recovery and admission-control change")
                self.policy["reviewed_assignments"] = [self.reviewed_grant(head, [recovery, path])]
                self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 1)

    def test_admission_paths_remain_protected_when_policy_omits_them(self):
        for path in (
            "governance/policies/agent-team.json",
            "engineering_os/agent_team.py",
            "governance/agent-roles.json",
            "tests/test_agent_team.py",
            "engineering_os/agent-team.json",
            "engineering_os/agent-roles.json",
        ):
            with self.subTest(path=path):
                checker.git(self.root, "reset", "--hard", self.base)
                self.write(path)
                head = self.commit("admission-control-only change")
                self.policy.pop("reviewed_assignments", None)
                self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 1)


    def test_reviewed_assignment_cannot_change_security_or_verification_controls(self):
        recovery = "addons/Reviewed-Adapter.txt"
        self.write(recovery)
        recovery_head = self.commit("eligible recovery fixture")
        self.policy["reviewed_assignments"] = [self.reviewed_grant(recovery_head, [recovery])]
        self.addCleanup(self.policy.pop, "reviewed_assignments", None)
        self.assertEqual(self.run_gate(recovery_head, head_ref="recovery/fixture"), 0)
        for path in (
            ".github/workflows/security.yml", "scripts/security_scan.py",
            "tests/test_security_scan.py", ".github/workflows/future-gate.yml",
            "engineering_os/governor.py", "sdk/engineering_sdk.py",
            "hooks/hooks.json", "integrations/context7/guard.py",
            "integrations/context7/probe.py", "integrations/context7/mcp.json",
            "integrations/context7/reviewed-surface.json", "SECURITY.md",
        ):
            with self.subTest(path=path):
                checker.git(self.root, "reset", "--hard", recovery_head)
                self.write(path)
                head = self.commit("mixed recovery and gate-control change")
                self.policy["reviewed_assignments"] = [self.reviewed_grant(head, [recovery, path])]
                with patch.dict(self.policy, {"eligible_offline_recovery_paths": [recovery, path]}):
                    self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 1)

    def test_reviewed_assignment_requires_separate_trusted_eligible_paths(self):
        recovery = "addons/Reviewed-Adapter.txt"
        self.write(recovery)
        head = self.commit("eligible recovery fixture")
        self.policy["reviewed_assignments"] = [self.reviewed_grant(head, [recovery])]
        self.addCleanup(self.policy.pop, "reviewed_assignments", None)
        self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 0)
        for eligible in ([], None, [recovery, recovery], ["notes/other.txt"], recovery):
            with self.subTest(eligible=eligible):
                with patch.dict(self.policy, {"eligible_offline_recovery_paths": eligible}):
                    self.assertEqual(self.run_gate(head, head_ref="recovery/fixture"), 1)


if __name__ == "__main__":
    unittest.main()
