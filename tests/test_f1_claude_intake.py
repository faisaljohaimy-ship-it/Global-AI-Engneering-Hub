"""Claude-lane intake batch 1: provenance, selection, static review and acceptance.

The batch is staged under intake/claude. Codex alone writes the shared index, so these
tests prove the proposed rows would pass the shared index's own validation and select
correctly through engineering_os.on_demand, and that each imported tool does its job
on synthetic data. Nothing here calls a model or the network.
"""

import ast
import importlib.util
import json
import pathlib
import re
import shutil
import tempfile
import unittest

from engineering_os import gaie_router, skill_fabric

ROOT = pathlib.Path(__file__).resolve().parents[1]
LANE = ROOT / "intake/claude"
SPEC = importlib.util.spec_from_file_location("f1_claude_intake_qualify", LANE / "qualify.py")
qualify = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qualify)

INTAKE_FIELDS = {"id", "kind", "gap", "publisher", "source", "revision", "license", "permissions", "cost",
                 "publisher_evidence", "installed_provenance", "sha256", "disposition", "license_sha256"}
DISPOSITIONS = {"imported", "next-claude-batch", "not-imported", "reference-only", "codex-lane", "duplicate"}
HEX64 = re.compile(r"[0-9a-f]{64}")
HEX40 = re.compile(r"[0-9a-f]{40}")


def _frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    fields = {}
    for line in (match.group(1).splitlines() if match else []):
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return tree, names


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = qualify.load_manifest()
        cls.policy = json.loads(qualify.POLICY.read_text(encoding="utf-8"))

    def test_lane_and_base(self):
        self.assertEqual(self.manifest["schema"], "gaie.f1.claude-intake.v1")
        self.assertEqual(self.manifest["lane"], "claude")
        self.assertRegex(self.manifest["base"]["revision"], HEX40)

    def test_rows_pass_the_shared_index_rules(self):
        allowed = {"id", "layers", "baseline", "intents", "focus_any", "scopes", "comprehensive", "role", "reason",
                   "triggers", "local_tool", "evidence_inputs"}
        for row in self.manifest["proposed_skill_rows"]:
            with self.subTest(row=row["id"]):
                self.assertLessEqual(set(row), allowed)
                self.assertRegex(row["id"], skill_fabric._ID)
                self.assertTrue(row["layers"] and all(skill_fabric._LAYER.fullmatch(layer) for layer in row["layers"]))
                self.assertTrue(row["role"].strip() and row["reason"].strip())
                self.assertFalse(row.get("baseline", False))
                self.assertTrue(row["intents"] and set(row["intents"]) <= set(self.policy["intents"]))
                groups = row["triggers"]
                self.assertTrue(1 <= len(groups) <= 4)
                for group in groups:
                    self.assertTrue(1 <= len(group) <= 12)
                    self.assertEqual(len(group), len(set(group)))
                    for token in group:
                        self.assertTrue(token.isalnum() and len(token) <= 40, token)
                        # The selector compares tokens to normalize(prompt) verbatim.
                        self.assertEqual(gaie_router.normalize(token), [token], token)
                self.assertRegex(row["local_tool"], r"[a-z0-9-]+/[a-z0-9-]+")

    def test_rows_are_new_and_tools_are_recorded(self):
        existing = {row["id"] for row in self.policy["skills"]}
        existing_tools = {row["local_tool"] for row in self.policy["skills"] if "local_tool" in row}
        tools = {row["id"] for row in self.manifest["shared_intake"] if row["kind"] == "tool"}
        for row in self.manifest["proposed_skill_rows"]:
            self.assertNotIn(row["id"], existing)
            self.assertNotIn(row["local_tool"], existing_tools)
            self.assertIn(row["local_tool"], tools)

    def test_shared_index_is_untouched(self):
        data, _ = skill_fabric.load()
        staged = {row["id"] for row in self.manifest["proposed_skill_rows"]}
        self.assertFalse(staged & {row["id"] for row in data["skills"]})

    def test_skill_documents(self):
        for row in self.manifest["proposed_skill_rows"]:
            with self.subTest(row=row["id"]):
                fields = _frontmatter(LANE / "skills" / row["id"] / "SKILL.md")
                self.assertEqual(fields.get("name"), row["id"])
                self.assertTrue(0 < len(fields.get("description", "")) <= 1024)
                self.assertNotRegex(fields["description"], r"[<>]")

    def test_intake_records_match_the_files(self):
        for record in self.manifest["shared_intake"]:
            with self.subTest(record=record["id"]):
                self.assertLessEqual(INTAKE_FIELDS, set(record))
                self.assertIn(record["kind"], {"skill", "tool"})
                path = ROOT / record["installed_provenance"]
                self.assertTrue(path.is_file() and LANE in path.resolve().parents)
                self.assertEqual(qualify.sha256(path), record["sha256"])
                self.assertRegex(record["license_sha256"], HEX64)
                if record["source"].startswith("https://github.com/") and HEX40.fullmatch(record["revision"]):
                    self.assertIn(record["revision"], record["source"])
                licences = [candidate for candidate in (path.parent / "LICENSE", path.parent.parent / "LICENSE")
                            if candidate.is_file()]
                if licences:
                    self.assertEqual(qualify.sha256(licences[0]), record["license_sha256"])
                else:
                    self.assertIn("license_provenance", record)

    def test_reviewed_entries(self):
        reviewed = self.manifest["reviewed"]
        self.assertEqual(len(reviewed), len({row["id"] for row in reviewed}))
        for row in reviewed:
            with self.subTest(row=row["id"]):
                self.assertIn(row["lane"], {"claude", "codex", "shared"})
                self.assertIn(row["disposition"], DISPOSITIONS)
                self.assertTrue(row["reason"].strip() and row["license"].strip())
                self.assertIn(row["independent_check"], {"confirm-import", "downgrade-reference", "not-run"})
        imported = [row for row in reviewed if row["disposition"] == "imported"]
        self.assertEqual({row["lane"] for row in imported}, {"claude"})
        self.assertEqual(len(imported), len(self.manifest["proposed_skill_rows"]))


class SelectionTests(unittest.TestCase):
    """Selection through the shared index's own loader on a consolidated private copy."""

    def test_consolidated_policy_passes_the_shared_loader(self):
        manifest = qualify.load_manifest()
        with qualify.consolidated(manifest):
            data, root = skill_fabric.load()
            for row in manifest["proposed_skill_rows"]:
                self.assertTrue(skill_fabric._available(root, row["id"]))
        self.assertLessEqual({row["id"] for row in manifest["proposed_skill_rows"]},
                             {row["id"] for row in data["skills"]})
        self.assertEqual(skill_fabric._paths()[0], qualify.POLICY)

    def test_router_cases(self):
        with qualify.consolidated():
            for case, prompt, intent, expected in qualify.SELECTION_CASES:
                with self.subTest(case=case):
                    self.assertEqual(qualify.route(prompt, intent), expected)

    def test_every_lane_row_is_reachable_alone(self):
        index = qualify.selection_index()
        for row in qualify.load_manifest()["proposed_skill_rows"]:
            words = [group[0] for group in row["triggers"]]
            self.assertEqual(index.select(words, row["intents"][0], require_unique=True)["id"], row["id"])


class StaticReviewTests(unittest.TestCase):
    def test_session_analyzer_reads_files_only(self):
        source = (LANE / "skills/session-usage-report/scripts/analyze-sessions.mjs").read_text(encoding="utf-8")
        modules = set(re.findall(r"^import\s.*?from\s+['\"](?:node:)?([\w/]+)['\"]", source, re.M))
        self.assertEqual(modules, {"fs", "os", "path", "readline"})
        for forbidden in ("require(", "child_process", "http", "net", "fetch(", "writeFile", "appendFile",
                          "createWriteStream", "unlink", "rmSync", "import("):
            self.assertNotIn(forbidden, source, forbidden)

    def test_docs_drift_runs_git_only(self):
        path = LANE / "skills/docs-sync-audit/scripts/docs_drift.py"
        tree, names = _imports(path)
        self.assertLessEqual(names, {"__future__", "argparse", "json", "re", "shutil", "subprocess", "sys", "pathlib"})
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                 and node.func.value.id == "subprocess"]
        self.assertEqual(len(calls), 1)
        argv = calls[0].args[0]
        self.assertIsInstance(argv, ast.List)
        self.assertEqual(ast.unparse(argv.elts[0]), "git")
        self.assertIn("timeout", {keyword.arg for keyword in calls[0].keywords})
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "open":
                modes = [arg for arg in node.args[1:2]] + [k.value for k in node.keywords if k.arg == "mode"]
                for mode in modes:
                    self.assertNotRegex(ast.literal_eval(mode), r"[wax+]")
        self.assertNotRegex(path.read_text(encoding="utf-8"), r"\.write_(text|bytes)\(")

    def test_span_check_has_no_exporter_but_memory(self):
        path = LANE / "skills/otel-trace-check/scripts/check_spans.py"
        _, names = _imports(path)
        self.assertLessEqual(names, {"argparse", "importlib", "json", "pathlib", "sys", "opentelemetry"})
        source = path.read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"\b(\w+SpanExporter)\b", source)), {"InMemorySpanExporter"})
        self.assertNotRegex(source.lower(), r"otlp|socket|urllib|requests|http\.client")

    def test_lock_is_hash_pinned(self):
        text = (LANE / "skills/otel-trace-check/requirements.lock").read_text(encoding="utf-8")
        pins = dict(re.findall(r"^([a-z0-9-]+)==(\S+)", text, re.M))
        self.assertEqual(set(pins), set(qualify.OTEL_PACKAGES))
        blocks = re.split(r"^(?=[a-z0-9-]+==)", text, flags=re.M)
        for block in blocks:
            if "==" in block.split("\n", 1)[0]:
                self.assertRegex(block, r"--hash=sha256:[0-9a-f]{64}")
        self.assertEqual((LANE / "skills/otel-trace-check/requirements.in").read_text().split(),
                         [f"opentelemetry-sdk=={pins['opentelemetry-sdk']}"])


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp(prefix="f1-claude-intake-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)

    @unittest.skipUnless(shutil.which("git"), "git is absent")
    def test_docs_drift(self):
        result = qualify.run_docs_drift(qualify.docs_fixture(self.scratch / "docs"))
        self.assertEqual(result["exit"], 0)
        self.assertEqual(result["findings"], qualify.DOCS_EXPECTED)
        self.assertFalse(result["env_value_printed"])

    def test_session_report(self):
        major = qualify.node_major()
        if not major or major < 18:
            self.skipTest("Node.js 18 or later is absent")
        result = qualify.run_session_report(qualify.sessions_fixture(self.scratch / "sessions"))
        self.assertEqual(result, qualify.SESSION_EXPECTED)

    def test_trace_check(self):
        python = qualify.otel_python()
        if not python:
            self.skipTest("set GAIE_F1_OTEL_PYTHON to an interpreter with the hash-pinned SDK")
        self.assertEqual(qualify.otel_versions(python),
                         {"opentelemetry-api": "1.45.2", "opentelemetry-sdk": "1.45.2",
                          "opentelemetry-semantic-conventions": "0.66b2", "typing-extensions": "4.16.0"})
        self.assertEqual(qualify.run_trace_check(python, self.scratch), qualify.OTEL_EXPECTED)


class ExitStatusTests(unittest.TestCase):
    """qualify.py fails on any wrong result, and --write never records an incomplete run."""

    def passing(self):
        return {"docs_drift": {"exit": 0, "findings": qualify.DOCS_EXPECTED, "env_value_printed": False},
                "selection": {"cases": [{"selected": True, "expected": True}]},
                "session_report": dict(qualify.SESSION_EXPECTED), "trace_check": dict(qualify.OTEL_EXPECTED)}

    def run_main(self, result, *argv):
        import contextlib, io
        from unittest import mock
        target = pathlib.Path(tempfile.mkdtemp()) / "evidence.json"
        self.addCleanup(shutil.rmtree, target.parent)
        err = io.StringIO()
        with mock.patch.object(qualify, "qualify", return_value=({}, result, {})), \
                mock.patch.object(qualify, "evidence", return_value={"stub": True}), \
                mock.patch.object(qualify, "EVIDENCE", target), mock.patch.object(qualify, "ROOT", target.parent), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = qualify.main(list(argv))
        return code, target.exists(), err.getvalue()

    def test_every_check_counts(self):
        self.assertEqual(qualify.check_results(self.passing()), ([], []))
        self.assertEqual(self.run_main(self.passing(), "--write")[:2], (0, True))
        for name, broken in (("session_report", {**qualify.SESSION_EXPECTED, "api_calls": 3}),
                             ("trace_check", {**qualify.OTEL_EXPECTED, "invalid_contract_exit": 0}),
                             ("docs_drift", {"exit": 0, "findings": [], "env_value_printed": False}),
                             ("selection", {"cases": [{"selected": False, "expected": True}]})):
            with self.subTest(name=name):
                result = {**self.passing(), name: broken}
                self.assertEqual(qualify.check_results(result), ([name], []))
                code, written, err = self.run_main(result, "--write")
                self.assertEqual((code, written), (1, False))
                self.assertIn(name, err)
                self.assertEqual(self.run_main(result)[0], 1)

    def test_a_skipped_check_blocks_only_the_evidence_write(self):
        for name in ("session_report", "trace_check"):
            with self.subTest(name=name):
                result = {**self.passing(), name: {"skipped": "absent here"}}
                self.assertEqual(qualify.check_results(result), ([], [name]))
                self.assertEqual(self.run_main(result)[:2], (0, False))
                code, written, err = self.run_main(result, "--write")
                self.assertEqual((code, written), (1, False))
                self.assertIn("skipped", err)


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = qualify.EVIDENCE.read_text(encoding="utf-8")
        cls.data = json.loads(cls.text)
        cls.manifest = qualify.load_manifest()

    def test_bound_to_these_sources(self):
        self.assertEqual(self.data["sources"], qualify.source_files())
        self.assertEqual(self.data["base_revision"], self.manifest["base"]["revision"])

    def test_recorded_outcomes(self):
        acceptance = self.data["acceptance"]
        self.assertEqual(acceptance["docs_drift"], {"exit": 0, "findings": qualify.DOCS_EXPECTED, "env_value_printed": False})
        self.assertEqual(acceptance["session_report"], qualify.SESSION_EXPECTED)
        expected = json.loads(json.dumps(qualify.OTEL_EXPECTED))
        self.assertEqual(acceptance["trace_check"], expected)
        self.assertEqual(self.data["environment"]["otel"]["opentelemetry-sdk"], "1.45.2")
        for case in self.data["selection"]["cases"]:
            self.assertEqual(case["selected"], case["expected"], case["case"])
            self.assertEqual((case["model_calls"], case["tool_calls"]), (0, 0))
        self.assertEqual(len(self.data["selection"]["cases"]), len(qualify.SELECTION_CASES))

    def test_counts_and_limits(self):
        counts = self.data["counts"]
        self.assertEqual(counts["reviewed"], len(self.manifest["reviewed"]))
        self.assertEqual(counts["claude_lane_skills_staged"], len(self.manifest["proposed_skill_rows"]))
        self.assertEqual(counts["installed"]["codex"], 0)
        self.assertFalse(counts["counted_as_ready"])
        self.assertTrue(self.data["not_proven"])

    def test_no_private_paths(self):
        for marker in ("/tmp/", "/home/", "/root", "scratchpad", "SYNTHETIC-PROMPT-TEXT"):
            self.assertNotIn(marker, self.text)


if __name__ == "__main__":
    unittest.main()
