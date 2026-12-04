"""Exercise the offline snapshot researcher with synthetic inputs.

SPDX-License-Identifier: MIT
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools/offline-snapshot-research/search.py"


class OfflineResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="offline-research-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "snapshots"
        self.root.mkdir()
        self.source = self.root / "policy.md"
        self.source.write_text("# Policy\nRollback requires a review.\nالفهرسة تُسرّع البحث.\n")
        self.outside = self.root.parent / "outside.txt"
        self.outside.write_text("private fixture outside the allowed root")

    def run_search(self, words, *args, code=0, root=None):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(TOOL), "--root", str(root or self.root), *args],
            input=words, text=True, capture_output=True, timeout=5, check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertFalse(result.stderr)
        return json.loads(result.stdout)

    def test_exact_lines_and_source_hash(self):
        result = self.run_search("review ROLLBACK", "--source", "policy.md")
        hit, = result["citations"]
        self.assertEqual(result["status"], "matched")
        self.assertEqual((hit["path"], hit["line"], hit["quote"]), ("policy.md", 2, "Rollback requires a review."))
        self.assertEqual(hit["source_sha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(hit["line_sha256"], hashlib.sha256(hit["quote"].encode()).hexdigest())

    def test_arabic_folding(self):
        result = self.run_search("البحث تسرع", "--source", "policy.md")
        self.assertEqual(result["citations"][0]["line"], 3)

    def test_no_match(self):
        result = self.run_search("cloud support", "--source", "policy.md")
        self.assertEqual((result["status"], result["citations"]), ("no-results", []))

    def test_outside_and_noncanonical_paths_refused(self):
        for path in ("../outside.txt", str(self.outside), "elsewhere/../policy.md"):
            self.assertEqual(self.run_search("fixture", "--source", path, code=2)["status"], "refused")

    def test_root_parent_and_file_symlinks_refused(self):
        (self.root.parent / "alias").symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.run_search("review", "--source", "policy.md", root=self.root.parent / "alias", code=2)["status"],
                         "refused")
        (self.root / "linked-dir").symlink_to(self.root.parent, target_is_directory=True)
        (self.root / "linked-file.txt").symlink_to(self.outside)
        for path in ("linked-dir/outside.txt", "linked-file.txt"):
            self.assertEqual(self.run_search("fixture", "--source", path, code=2)["status"], "refused")

    def test_hardlink_and_fifo_refused(self):
        os.link(self.outside, self.root / "hard.txt")
        os.mkfifo(self.root / "pipe.txt")
        for path in ("hard.txt", "pipe.txt"):
            self.assertEqual(self.run_search("fixture", "--source", path, code=2)["status"], "refused")

    def test_dot_discovery_is_opt_in_and_only_reads_definitions(self):
        skill = self.root / ".agents/skills/invisible/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("description: quality reasoning oracle for synthetic review\n")
        (skill.parent / "cache.txt").write_text("oracle should remain unseen\n")
        agents = self.root / ".codex/agents"
        agents.mkdir(parents=True)
        (agents / "background.toml").write_text('name = "oracle"\n')
        (agents.parent / "config.toml").write_text('name = "oracle configuration"\n')
        # A hidden sibling can contain credential-shaped text and discovery must skip it.
        dummy_value = "synthetic-private-marker"
        (agents.parent / "auth.json").write_text(json.dumps({"token": dummy_value}))
        (agents / "auth.toml").write_text(f'password = "{dummy_value}"')
        result = self.run_search("oracle", "--definition-scope", ".agents/skills",
                                 "--definition-scope", ".codex/agents")
        self.assertEqual(result["files_read"], 2)
        self.assertEqual([hit["path"] for hit in result["citations"]],
                         [".agents/skills/invisible/SKILL.md", ".codex/agents/background.toml"])
        explicit = self.run_search("oracle", "--source", ".agents/skills/invisible/SKILL.md")
        self.assertEqual(explicit["files_read"], 1)
        for path in (".codex/config.toml", ".codex/auth.json", ".git/config", ".agents/skills/invisible/cache.txt"):
            self.assertEqual(self.run_search("oracle", "--source", path, code=2)["status"], "refused")

    def test_discovery_refuses_scope_symlink(self):
        (self.root / ".agents").symlink_to(self.root.parent, target_is_directory=True)
        self.assertEqual(self.run_search("fixture", "--definition-scope", ".agents/skills", code=2)["status"], "refused")

    def test_credential_text_refuses_entire_request_without_partial_results(self):
        (self.root / "sample.txt").write_text("password = SYNTHETIC_DO_NOT_RETURN\n")
        result = self.run_search("review", "--source", "policy.md", "--source", "sample.txt", code=2)
        self.assertEqual(result, {"status": "refused", "reason": "credential-shaped text refused"})

    def test_oversize_and_binary_refused(self):
        (self.root / "long.txt").write_bytes(b"x" * (256 * 1024 + 1))
        (self.root / "binary.txt").write_bytes(b"text\x00binary")
        for path in ("long.txt", "binary.txt"):
            self.assertEqual(self.run_search("example", "--source", path, code=2)["status"], "refused")

    def test_exact_marketplace_path_and_quote_boundary(self):
        metadata = self.root / ".agents/plugins/marketplace.json"
        metadata.parent.mkdir(parents=True)
        metadata.write_text('{"description": "catalog ' + ("a" * 400) + '"}\n')
        result = self.run_search("catalog", "--definition-scope", ".agents/plugins/marketplace.json")
        self.assertEqual(result["citations"][0]["path"], ".agents/plugins/marketplace.json")
        self.assertIsNone(result["citations"][0]["quote"])

    def test_aggregate_and_directory_entry_limits(self):
        paths = []
        for index in range(5):
            relative = f"snapshot-{index}.txt"
            (self.root / relative).write_bytes(b"x" * (256 * 1024))
            paths.extend(("--source", relative))
        self.assertEqual(self.run_search("irrelevant", *paths, code=2)["status"], "refused")
        scope = self.root / ".codex/agents"
        scope.mkdir(parents=True)
        for index in range(129):
            (scope / str(index)).mkdir()
        self.assertEqual(self.run_search("definition", "--definition-scope", ".codex/agents", code=2)["status"],
                         "refused")

    def test_bounds_and_inert_shell_text(self):
        marker = self.root / "unexpected"
        self.source.write_text(f"sample note: touch {marker}\n" + "note\n" * 12)
        result = self.run_search("note", "--source", "policy.md", "--limit", "2")
        self.assertEqual((result["matching_lines"], len(result["citations"])), (13, 2))
        self.assertFalse(marker.exists())
        self.assertEqual(self.run_search("x" * 257, "--source", "policy.md", code=2)["status"], "refused")


if __name__ == "__main__":
    assert [name for _, name in socket.if_nameindex()] == ["lo"], "run this qualification with network isolated"
    unittest.main()
