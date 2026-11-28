"""Offline regression coverage for the repository ownership gate."""

from collections import defaultdict
from contextlib import redirect_stderr, redirect_stdout
import io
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


if __name__ == "__main__":
    unittest.main()
