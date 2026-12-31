"""Verify automatic routing and discover trusted-state boundaries in a real Codex host."""

import json
import importlib.util
import os
import pathlib
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from engineering_os import automatic, automatic_hooks, gaie_memory, orchestration, project_registry, skill_fabric


ROOT = pathlib.Path(automatic.__file__).resolve().parents[1]
PROJECT = "demo-project"
ORIGIN = "https://github.com/faisaljohaimy-ship-it/gaie-fixture.git"
PRIVATE_MARKER = "fixture-content-should-never-leave-the-checkout"
AUDIT_PROMPTS = ("Audit this repository", "افحص هذا المستودع")


class AutomaticActivationTests(unittest.TestCase):
    def test_explicit_bilingual_index_audit_selects_only_the_review_skill(self):
        prompts = ("Audit PostgreSQL indexes in this repository", "افحص فهارس بوستغرس في هذا المستودع")
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                result = self.classify(prompt)
                self.assertEqual((result["status"], result["path"], result["skill"]),
                                 ("routed", "host-governed", "postgres-index-review"))
                self.assertIn("skills/postgres-index-review/SKILL.md", result["context"])
                self.assertNotIn("skills/gaie-audit/SKILL.md", result["context"])
                self.assertEqual(result["capabilities"], [])

    def test_explicit_manifest_audit_exposes_one_local_tool(self):
        for prompt in ("Audit skill YAML in this repository", "افحص ترويسة المهارة في هذا المستودع"):
            with self.subTest(prompt=prompt):
                result = self.classify(prompt)
                self.assertEqual(result["skill"], "skill-intake-validation")
                self.assertEqual(result["capabilities"], ["openai/codex-skill-validator"])

    def test_a_prompt_reuses_policy_validation_and_the_next_prompt_reads_it_again(self):
        with mock.patch.object(skill_fabric, "_load_policy", wraps=skill_fabric._load_policy) as load:
            self.assertEqual(self.classify("What is the capital of Oman?")["status"], "ignored")
            load.assert_not_called()
            self.classify("Audit PostgreSQL indexes in this repository")
            self.assertEqual(load.call_count, 1)
            self.classify("افحص ترويسة المهارة في هذا المستودع")
            self.assertEqual(load.call_count, 2)

    def test_ambiguous_on_demand_audit_does_not_expose_general_audit_tools(self):
        result = self.classify("Audit OpenAPI compatibility with Protobuf wire compatibility in this repository")
        self.assertEqual(result["status"], "needs-clarification")
        self.assertIsNone(result.get("skill"))
        self.assertEqual(result.get("capabilities", []), [])

    def test_qualified_routes_select_only_the_recorded_skill_and_tool(self):
        evidence_directory = ROOT / "docs/evidence"
        paths = [evidence_directory / "f1-codex-qualification.json"]
        paths.extend(path for path in sorted(evidence_directory.glob("f1-codex-qualification-wave*.json"))
                     if path.name != "f1-codex-qualification-wave2.json")  # Wave 2 has no route contract.
        for path in paths:
            evidence = json.loads(path.read_text())
            for route in evidence["local_routes"]:
                with self.subTest(prompt=route["prompt"]):
                    result = self.classify(route["prompt"])
                    self.assertEqual(result.get("skill"), route["skill"])
                    self.assertEqual(result.get("capabilities"), [route["tool"]])

    def test_scoped_audit_tools_stay_idle_for_neighboring_requests(self):
        cases = (
            ("Audit JavaScript module types in this repository", "microsoft/typescript"),
            ("Audit Casbin roles in this repository", "casbin/pycasbin"),
            ("Audit PostgreSQL column names in this repository", "electric-sql/pglite"),
            ("Audit SPDX expression allowlist in this repository", "anchore/syft"),
            ("Audit PCM MP3 metadata in this repository", "ffmpeg/ffmpeg"),
            ("Audit Git diff line budget in this repository", "gnu/diffutils"),
            ("Audit Kubernetes Deployment schema in this repository", "yannh/kubeconform"),
            ("Audit the text policy in this repository", "editorconfig-checker/editorconfig-checker"),
            ("Audit GoogleTest test names in this repository", "google/googletest"),
            ("Audit npm workspace lockfile links in this repository", "pnpm/pnpm"),
            ("Audit a Helm Deployment render fixture in this repository", "helm/helm"),
            ("Audit npm lockfile advisories in this repository", "google/osv-scanner"),
            ("Audit Valkey memory configuration in this repository", "valkey-io/valkey"),
            ("Audit Python lint for unused imports in this repository", "python/cpython"),
            ("Audit Git repository size in this repository", "git/git"),
            ("Audit HTTPX dependency versions in this repository", "encode/httpx"),
            ("Audit Graphviz node label spelling in this repository", "mdaines/viz-js"),
            ("Audit Polars column names in this repository", "pola-rs/polars"),
            ("Audit the dependency version range in this repository", "tox-dev/pipdeptree"),
            ("Audit GitIgnore comments in this repository", "cpburnz/python-pathspec"),
            ("Audit WebAssembly memory usage in this repository", "WebAssembly/wabt"),
            ("Audit Pydantic AI release information in this repository", "pydantic/pydantic-ai"),
            ("Audit Inspect AI release notes in this repository", "UKGovernmentBEIS/inspect_ai"),
            ("Audit shell dependencies in this repository", "mvdan/sh"),
            ("Audit a Git patch without applying changes in this repository", "stefankoegl/python-json-patch"),
            ("Audit OpenTofu provider configuration in this repository", "opentofu/opentofu"),
            ("Audit JSON object syntax in this repository", "pygments/pygments"),
            ("Audit image names in this repository", "python-pillow/Pillow"),
            ("Audit dateutil version information in this repository", "dateutil/dateutil"),
            ("Audit a Docker image inventory in this repository", "hadolint/hadolint"),
            ("Audit Python dependency versions in this repository", "PyCQA/isort"),
            ("Audit NATS deployment settings in this repository", "nats-io/nats-server"),
            ("Audit Markdown links in this repository", "hukkin/mdformat"),
            ("Audit Arrow dependency versions in this repository", "apache/arrow"),
            ("Audit WebAssembly memory usage in this repository", "bytecodealliance/wasmtime"),
            ("Audit JSON indentation in this repository", "trailofbits/rfc8785.py"),
            ("Audit a list of labels in this repository", "rapidfuzz/RapidFuzz"),
            ("Audit ONNX runtime version in this repository", "onnx/onnx"),
            ("Audit Bazel lockfile syntax in this repository", "bazelbuild/buildtools"),
            ("Audit UTC date parsing in this repository", "spulec/freezegun"),
            ("Audit a Markdown table width in this repository", "Textualize/rich"),
            ("Audit a JSON Schema release note in this repository", "python-jsonschema/jsonschema"),
            ("Audit a NetworkX graph export in this repository", "networkx/networkx"),
            ("Audit CSS selector ordering in this repository", "Kozea/tinycss2"),
            ("Audit gettext placeholders in this repository", "izimobil/polib"),
            ("Audit Jinja2 template rendering speed in this repository", "pallets/jinja"),
            ("Audit service URLs in this repository", "python-hyper/rfc3986"),
            ("Audit a unit label style guide in this repository", "hgrecco/pint"),
            ("Audit a Z3 release note in this repository", "Z3Prover/z3"),
            ("Audit a regex dependency version in this repository", "mrabarnett/mrab-regex"),
            ("Audit an NDJSON export schema in this repository", "wbolster/jsonlines"),
            ("Audit Hyperfine release notes in this repository", "sharkdp/hyperfine"),
            ("Audit a spreadsheet input format in this repository", "jmcnamara/XlsxWriter"),
            ("Audit a PDFMiner dependency version in this repository", "pdfminer/pdfminer.six"),
            ("Audit Word file size in this repository", "python-openxml/python-docx"),
            ("Audit a pathvalidate dependency pin in this repository", "thombashi/pathvalidate"),
            ("Audit CSS whitespace in this repository", "google/brotli"),
            ("Audit Difftastic release notes in this repository", "Wilfred/difftastic"),
            ("Audit a JSON export format in this repository", "msgpack/msgpack-python"),
            ("Audit structured log retention in this repository", "hynek/structlog"),
            ("Audit fsspec release notes in this repository", "fsspec/filesystem_spec"),
            ("Audit Codex startup hook timing in this repository", "pytest-dev/pluggy"),
            ("Audit cachetools package metadata in this repository", "tkem/cachetools"),
            ("Audit a public WebSocket API schema in this repository", "python-websockets/websockets"),
            ("Audit Shapely release history in this repository", "shapely/shapely"),
            ("Audit JSON Patch application in this repository", "stefankoegl/python-json-pointer"),
            ("Audit scheduled job permissions in this repository", "pallets-eco/croniter"),
            ("Audit Arabic terminal cell width in this repository", "MeirKriheli/python-bidi"),
            ("Audit Click release metadata in this repository", "pallets/click"),
            ("Audit a QR camera capture in this repository", "lincolnloop/python-qrcode"),
            ("Audit Tenacity package metadata in this repository", "jd/tenacity"),
            ("Audit dotenv release metadata in this repository", "theskumar/python-dotenv"),
            ("Audit HTTP/1 stream isolation in this repository", "python-hyper/h2"),
            ("Audit platformdirs release metadata in this repository", "tox-dev/platformdirs"),
            ("Audit PEP 508 dependency metadata in this repository", "pypa/pyproject-metadata"),
        )
        for prompt, tool in cases:
            with self.subTest(prompt=prompt):
                self.assertNotIn(tool, self.classify(prompt).get("capabilities", []))

    def test_new_local_audits_select_one_tool_in_english_and_arabic(self):
        cases = (
            ("python-name-lint-review", "astral-sh/ruff", (
                "Audit Python lint for unused imports in this repository",
                "افحص لينت أسماء بايثون في هذا المستودع",
            )),
            ("property-based-integer-contract-review", "hypothesisWorks/hypothesis", (
                "Audit integer bucket coverage with property tests in this repository",
                "افحص اختبار توليدي لتوزيع الأعداد على الفئات في هذا المستودع",
            )),
            ("rego-decision-table-review", "open-policy-agent/opa", (
                "Audit the OPA decision table in this repository",
                "افحص جدول قرارات ريغو في هذا المستودع",
            )),
        )
        for skill, tool, prompts in cases:
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    result = self.classify(prompt)
                    self.assertEqual((result["status"], result["path"], result.get("skill"), result.get("capabilities")),
                                     ("routed", "host-governed", skill, [tool]))

    def test_new_local_audits_require_a_complete_unambiguous_request(self):
        self.assertEqual(self.classify("What is a Rego decision table?")["status"], "ignored")
        generic = self.classify("Audit Python in this repository")
        self.assertEqual(generic["skill"], "gaie-audit")
        self.assertNotIn("astral-sh/ruff", generic["capabilities"])
        ambiguous = self.classify("Audit Python lint for unused imports and the OPA decision table in this repository")
        self.assertEqual(ambiguous["status"], "needs-clarification")
        self.assertEqual(ambiguous.get("capabilities", []), [])

    def test_mixed_spdx_attribution_and_expression_request_requires_scope(self):
        result = self.classify("Audit SPDX license expression allowlist in this repository")
        self.assertEqual(result["status"], "needs-clarification")
        self.assertEqual(result.get("capabilities", []), [])

    def test_mixed_openai_and_qwen_token_budget_match_requires_scope(self):
        result = self.classify("Audit Qwen prompt token budget in this repository")
        self.assertEqual(result["status"], "needs-clarification")
        self.assertEqual(result.get("capabilities", []), [])

    def test_pinned_snapshot_uses_metadata_for_a_thousand_skills(self):
        runtime = self.checkout / "engineering_os" / "automatic_hooks.py"
        runtime.parent.mkdir()
        runtime.write_text("# pinned runtime fixture\n")
        for number in range(1000):
            path = self.checkout / "skills" / f"fixture-{number}" / "SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("instruction body must stay in the Git object")
        self.git("add", "engineering_os", "skills")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "skills")
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.checkout, text=True).strip()
        spec = importlib.util.spec_from_file_location("pinned_dispatch", ROOT / "plugins/gaie-universal/hooks/dispatch.py")
        dispatcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dispatcher)
        snapshot = self.root / "snapshot"
        snapshot.mkdir()
        with mock.patch.object(dispatcher, "_git", wraps=dispatcher._git) as git:
            result = dispatcher._snapshot(self.checkout, revision, snapshot)
        self.assertEqual(len(result), 1000)
        self.assertIn("fixture-999", result)
        self.assertFalse((snapshot / "skills").exists())
        self.assertEqual((snapshot / runtime.relative_to(self.checkout)).read_bytes(), runtime.read_bytes())
        requests = [call.kwargs.get("stdin") for call in git.call_args_list if call.args[1] == "cat-file"]
        expected_blob = subprocess.check_output(["git", "hash-object", str(runtime)])
        self.assertEqual(requests, [expected_blob])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="gaie-automatic-test-")
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name).resolve()
        self.home = self.root / "gaie"
        self.checkout = self.root / "checkout"
        self.checkout.mkdir(mode=0o700)
        self.env = {"GAIE_HOME": str(self.home)}
        self.git("init", "-q")
        self.git("remote", "add", "origin", ORIGIN)
        (self.checkout / "README.md").write_text(PRIVATE_MARKER, encoding="utf-8")
        self.git("add", "README.md")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-qm", "base")
        project_registry.register(
            PROJECT, environ=self.env, apply=True, repository=ORIGIN,
            aliases=["Demo Project", "المشروع التجريبي"],
        )

    def git(self, *arguments):
        subprocess.run(
            ["git", "-C", str(self.checkout), *arguments],
            check=True, capture_output=True, timeout=10,
        )

    def classify(self, prompt, **extra_env):
        return automatic.classify(prompt, self.checkout, environ={**self.env, **extra_env})

    def hook_environment(self, **extra_env):
        return {
            **self.env, "PATH": os.defpath, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", **extra_env,
        }

    def run_hook(self, payload, **extra_env):
        return subprocess.run(
            [sys.executable, "-m", "engineering_os.automatic_hooks"],
            env=self.hook_environment(**extra_env), cwd=self.checkout, input=payload,
            capture_output=True, text=True, timeout=10,
        )

    def test_implicit_audit_routes_in_english_and_arabic_without_writes(self):
        before = (self.checkout / "README.md").read_bytes()
        for prompt in AUDIT_PROMPTS:
            with self.subTest(prompt=prompt):
                result = self.classify(prompt)
                self.assertEqual((result["status"], result["intent"], result["path"]),
                                 ("routed", "audit", "local-read-only"))
                self.assertTrue(result["evidence"])
                self.assertIsInstance(result["context"], str)
                self.assertTrue(result["context"])
                self.assertNotIn(PRIVATE_MARKER, json.dumps(result))
        self.assertEqual((self.checkout / "README.md").read_bytes(), before)
        self.assertFalse((self.home / "memory").exists())

    def test_qualified_audit_stays_advisory_without_full_inventory(self):
        with mock.patch.object(automatic.gaie_inventory, "inventory") as inventory:
            result = self.classify("Audit only the tests in this repository", GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual((result["status"], result["intent"], result["path"]),
                         ("routed", "audit", "host-governed"))
        self.assertFalse(result.get("evidence"))
        inventory.assert_not_called()
        self.assertFalse((self.home / "memory").exists())

    def test_nested_git_checkout_does_not_affect_parent_audit_metrics(self):
        before = self.classify(AUDIT_PROMPTS[0])
        nested = self.checkout / "independent-project"
        nested.mkdir()
        subprocess.run(["git", "-C", str(nested), "init", "-q"],
                       check=True, capture_output=True, timeout=10)
        (nested / "tests").mkdir()
        (nested / "tests" / "test_nested.py").write_text(PRIVATE_MARKER, encoding="utf-8")
        workflows = nested / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "nested.yml").write_text(PRIVATE_MARKER, encoding="utf-8")
        after = self.classify(AUDIT_PROMPTS[0])
        self.assertEqual(after["path"], "local-read-only")
        self.assertEqual(after["evidence"]["metrics"], before["evidence"]["metrics"])
        self.assertEqual(after["evidence"]["sha256"], before["evidence"]["sha256"])

    def test_audit_refuses_a_checkout_after_git_origin_changes(self):
        self.git("remote", "set-url", "origin", "https://github.com/faisaljohaimy-ship-it/unregistered-fixture.git")
        for prompt in AUDIT_PROMPTS:
            with self.subTest(prompt=prompt):
                result = self.classify(prompt, GAIE_AUTOMATIC_RECORD="1")
                self.assertEqual(result["status"], "needs-clarification")
                self.assertFalse(result.get("evidence"))
        self.assertFalse((self.home / "memory").exists())

    def test_unrelated_prompt_has_no_context_or_persistence(self):
        result = self.classify("What is the capital of France?", GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(result["status"], "ignored")
        self.assertFalse(result.get("context"))
        self.assertFalse((self.home / "memory").exists())

    def test_recording_is_project_scoped_and_excludes_source_and_prompt_text(self):
        result = self.classify(AUDIT_PROMPTS[0], GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(result["status"], "routed")
        self.assertIn(result["evidence"]["memory_status"], {"stored", "duplicate", "merged"})
        fresh = subprocess.run(
            [sys.executable, "-m", "engineering_os.automatic", "--cwd", str(self.checkout)],
            env=self.hook_environment(GAIE_AUTOMATIC_RECORD="1"), input=AUDIT_PROMPTS[1],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        repeated = json.loads(fresh.stdout)
        self.assertEqual(repeated["evidence"]["memory_id"], result["evidence"]["memory_id"])
        rows = gaie_memory.Memory(PROJECT, environ=self.env).entries()
        self.assertEqual(len(rows), 1)
        stored = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn(PRIVATE_MARKER, stored)
        self.assertNotIn(AUDIT_PROMPTS[0], stored)
        self.assertNotIn(str(self.checkout), stored)
        evidence = [receipt for row in rows for receipt in row["evidence"]]
        self.assertTrue(evidence)
        for receipt in evidence:
            self.assertEqual(set(receipt), {"kind", "sha256"})
            self.assertRegex(receipt["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(gaie_memory.Memory("other-project", environ=self.env).entries(), [])

    def test_recording_recovers_an_expired_automatic_worker_lease(self):
        write_error = OSError("fixture stopped after claiming the receipt")
        with mock.patch.object(gaie_memory.Memory, "add", side_effect=write_error):
            interrupted = self.classify(AUDIT_PROMPTS[0], GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(interrupted["evidence"]["memory_status"], "unavailable")
        directory = self.home / "automatic" / "tasks" / PROJECT
        store = orchestration.TaskStore(directory)
        [active] = store.tasks()
        self.assertEqual(active["status"], "active")
        self.assertEqual(active["owner"], automatic.AUTOMATIC_WORKER)

        busy = self.classify(AUDIT_PROMPTS[0], GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(busy["evidence"]["memory_status"], "busy")
        self.assertFalse((self.home / "memory").exists())

        expired_at = active["lease"]["expires_at"] + 1
        expiring_store = orchestration.TaskStore(directory, clock=lambda: expired_at)
        with (
            mock.patch.object(automatic.orchestration, "TaskStore", return_value=expiring_store),
            mock.patch.object(automatic.time, "time", return_value=expired_at),
        ):
            recovered = self.classify(AUDIT_PROMPTS[1], GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(recovered["evidence"]["memory_status"], "stored")
        self.assertEqual(recovered["evidence"]["task_status"], "review")
        self.assertEqual(len(gaie_memory.Memory(PROJECT, environ=self.env).entries()), 1)
        events = store.snapshot()["events"]
        self.assertEqual([event["operation"] for event in events],
                         ["create", "claim", "recover", "claim", "submit"])

    def test_changed_revision_can_record_despite_an_abandoned_previous_lease(self):
        with mock.patch.object(gaie_memory.Memory, "add", side_effect=OSError("interrupted fixture write")):
            first = self.classify(AUDIT_PROMPTS[0], GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(first["evidence"]["memory_status"], "unavailable")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "--allow-empty", "-qm", "different revision")
        directory = self.home / "automatic" / "tasks" / PROJECT
        [abandoned] = orchestration.TaskStore(directory).tasks()
        expired_at = abandoned["lease"]["expires_at"] + 1
        advanced_store = orchestration.TaskStore(directory, clock=lambda: expired_at)
        with (
            mock.patch.object(automatic.orchestration, "TaskStore", return_value=advanced_store),
            mock.patch.object(automatic.time, "time", return_value=expired_at),
        ):
            second = self.classify(AUDIT_PROMPTS[0], GAIE_AUTOMATIC_RECORD="1")
        self.assertEqual(second["evidence"]["memory_status"], "stored")
        self.assertEqual(second["evidence"]["task_status"], "review")
        self.assertNotEqual(first["evidence"]["sha256"], second["evidence"]["sha256"])
        tasks = advanced_store.tasks()
        self.assertEqual({row["status"] for row in tasks}, {"active", "review"})
        self.assertEqual(len({row["branch"] for row in tasks}), 2)

    def test_mutating_requests_do_not_create_an_automatic_execution_receipt(self):
        for prompt, intent in (("Fix the failing tests here", "repair"), ("Deploy this repository", "release")):
            with self.subTest(prompt=prompt):
                result = self.classify(prompt, GAIE_AUTOMATIC_RECORD="1")
                self.assertEqual((result["status"], result["intent"], result["path"]),
                                 ("routed", intent, "approval-required"))
                self.assertFalse(result.get("evidence"))
        self.assertFalse((self.home / "memory").exists())

    def test_prompt_with_multiple_registered_projects_does_not_start_local_work(self):
        project_registry.register(
            "second-project", environ=self.env, apply=True,
            repository="https://github.com/faisaljohaimy-ship-it/gaie-fixture-second.git",
            aliases=["Other Project", "المشروع الآخر"],
        )
        for prompt in (
            "Audit Demo Project and Other Project",
            "Audit Demo Project and Unregistered Project",
            "افحص المشروع التجريبي والمشروع الآخر",
        ):
            with self.subTest(prompt=prompt):
                result = self.classify(prompt, GAIE_AUTOMATIC_RECORD="1")
                self.assertEqual(result["status"], "needs-clarification")
                self.assertFalse(result.get("evidence"))
        self.assertFalse((self.home / "memory").exists())

    def test_prompt_hook_accepts_native_envelope_and_abstains_for_unrelated_input(self):
        for prompt in (*AUDIT_PROMPTS, "What is the capital of France?"):
            with self.subTest(prompt=prompt):
                event = {
                    "hook_event_name": "UserPromptSubmit", "cwd": str(self.checkout),
                    "prompt": prompt, "session_id": "fixture-thread",
                    "transcript_path": str(self.root / "unused.jsonl"),
                }
                run = self.run_hook(json.dumps(event))
                self.assertEqual(run.returncode, 0, run.stderr)
                if prompt in AUDIT_PROMPTS:
                    output = json.loads(run.stdout)["hookSpecificOutput"]
                    self.assertEqual(output["hookEventName"], "UserPromptSubmit")
                    self.assertTrue(output["additionalContext"])
                    self.assertNotIn(PRIVATE_MARKER, run.stdout)
                else:
                    self.assertFalse(run.stdout.strip())

    def test_prompt_hook_abstains_for_invalid_and_child_events(self):
        event = {"hook_event_name": "UserPromptSubmit", "cwd": str(self.checkout), "prompt": AUDIT_PROMPTS[0]}
        for payload in (
            "{malformed",
            " " * (128 * 1024 + 1),
            json.dumps({**event, "agent_id": "fixture-child"}),
            json.dumps({**event, "cwd": "relative/path"}),
            json.dumps({**event, "hook_event_name": "UnsupportedEvent"}),
        ):
            with self.subTest(payload_length=len(payload)):
                run = self.run_hook(payload, GAIE_AUTOMATIC_RECORD="1")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertFalse(run.stdout.strip())
        self.assertFalse((self.home / "memory").exists())

    def test_pinned_plugin_runtime_routes_bilingual_prompts(self):
        revision = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True, timeout=10,
        ).strip()
        env = self.hook_environment(
            GAIE_AUTOMATIC_HUB_ROOT=str(ROOT), GAIE_AUTOMATIC_HUB_REVISION=revision,
        )
        dispatcher = ROOT / "plugins/gaie-universal/hooks/dispatch.py"
        for prompt in (*AUDIT_PROMPTS, "What is the capital of France?"):
            with self.subTest(prompt=prompt):
                payload = json.dumps({
                    "hook_event_name": "UserPromptSubmit", "cwd": str(self.checkout), "prompt": prompt,
                })
                run = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", str(dispatcher)],
                    env=env, cwd=self.checkout, input=payload, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                if prompt in AUDIT_PROMPTS:
                    context = json.loads(run.stdout)["hookSpecificOutput"]["additionalContext"]
                    self.assertIn("gaie-audit", context)
                    self.assertNotIn(PRIVATE_MARKER, context)
                else:
                    self.assertFalse(run.stdout.strip())

    def test_pinned_plugin_runtime_routes_with_a_git_that_lacks_no_lazy_fetch(self):
        """L6-QA-01: Git before 2.44 rejects --no-lazy-fetch (exit 129), which silenced routing."""
        real_git = shutil.which("git")
        shim = self.root / "old-git"
        shim.mkdir()
        (shim / "git").write_text(
            "#!/bin/sh\n"
            'for a in "$@"; do [ "$a" = --no-lazy-fetch ] && { echo "unknown option: $a" >&2; exit 129; }; done\n'
            f'[ "$GIT_NO_LAZY_FETCH" = 1 ] && [ -z "$GIT_ALLOW_PROTOCOL" ] || exit 3\nexec "{real_git}" "$@"\n')
        (shim / "git").chmod(0o755)
        revision = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True,
                                           timeout=10).strip()
        env = self.hook_environment(GAIE_AUTOMATIC_HUB_ROOT=str(ROOT), GAIE_AUTOMATIC_HUB_REVISION=revision,
                                    PATH=f"{shim}{os.pathsep}{os.defpath}")
        dispatcher = ROOT / "plugins/gaie-universal/hooks/dispatch.py"
        for prompt in AUDIT_PROMPTS:
            with self.subTest(prompt=prompt):
                run = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", str(dispatcher)], env=env, cwd=self.checkout,
                    input=json.dumps({"hook_event_name": "UserPromptSubmit", "cwd": str(self.checkout),
                                      "prompt": prompt}),
                    capture_output=True, text=True, timeout=10)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("gaie-audit", json.loads(run.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_codex_plugin_matches_startup_and_resume_once(self):
        manifest = json.loads((ROOT / "plugins/gaie-universal/hooks/hooks.json").read_text())
        groups = manifest["hooks"]["SessionStart"]
        for source in ("startup", "resume", "compact", "clear", "restartup", "resume-other", ""):
            with self.subTest(source=source):
                handlers = [hook for group in groups if re.search(group["matcher"], source)
                            for hook in group["hooks"]]
                self.assertEqual(len(handlers), 1 if source in ("startup", "resume") else 0)

    def test_resume_does_not_replay_orientation_or_consume_the_next_prompt(self):
        claude = ROOT / ".claude/f1-automatic/hook.py"
        session = {"cwd": str(self.checkout), "session_id": "fixture-thread"}

        def dispatch(client, event):
            payload = json.dumps({**session, **event})
            if client == "codex":
                run = self.run_hook(payload)
            else:
                mode = "start" if event["hook_event_name"] == "SessionStart" else "prompt"
                run = subprocess.run(
                    [sys.executable, "-I", "-B", str(claude), mode],
                    cwd=self.checkout, env=self.hook_environment(), input=payload,
                    capture_output=True, text=True, timeout=10,
                )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertNotIn(session["session_id"], run.stdout)
            self.assertNotIn(str(self.checkout), run.stdout)
            if not run.stdout.strip():
                return ""
            output = json.loads(run.stdout)["hookSpecificOutput"]
            self.assertEqual(output["hookEventName"], event["hook_event_name"])
            return output["additionalContext"]

        for client in ("codex", "claude"):
            with self.subTest(client=client):
                start = {"hook_event_name": "SessionStart", "source": "startup"}
                resume = {**start, "source": "resume"}
                orientation = dispatch(client, start)
                self.assertTrue(orientation.startswith(automatic.STARTUP_CONTEXT))
                self.assertEqual(orientation.count("F1 startup."), 1)
                self.assertLessEqual(len(orientation.encode()), 285 if client == "codex" else 1435)
                reminder = dispatch(client, resume)
                self.assertIn(automatic_hooks.RESUME_CONTEXT, reminder)
                self.assertEqual(reminder.count("F1 resume."), 1)
                self.assertNotIn("F1 startup.", reminder)
                self.assertLessEqual(len(reminder.encode()), 116 if client == "codex" else 1266)
                self.assertNotIn(automatic.START_CONTEXT, reminder)
                self.assertLess(len(reminder.encode()), len(orientation.encode()))
                self.assertFalse(dispatch(client, {**resume, "agent_id": "child"}))
                self.assertFalse(dispatch(client, {**resume, "cwd": str(self.root)}))
                submit = {"hook_event_name": "UserPromptSubmit"}
                self.assertFalse(dispatch(client, {**submit, "prompt": "مرحبا"}))
                route = dispatch(client, {**submit, "prompt": "افحص هذا المستودع"})
                self.assertIn("gaie-audit", route)
                self.assertNotIn(reminder, route)
                self.assertNotIn("F1 startup.", route)

    def test_startup_marker_requires_exact_source(self):
        event = {"hook_event_name": "SessionStart", "cwd": str(ROOT)}

        def guidance(**fields):
            result = automatic_hooks.context_from_event({**event, **fields})
            return result["hookSpecificOutput"]["additionalContext"]

        self.assertTrue(guidance(source="startup").startswith("F1 startup. "))
        self.assertEqual(guidance(source="resume"), automatic_hooks.RESUME_CONTEXT)
        self.assertEqual(guidance(), automatic.START_CONTEXT)
        self.assertNotIn("F1 startup.", automatic.START_CONTEXT)
        self.assertNotIn("F1 resume.", automatic.START_CONTEXT)
        for source in (None, "", "clear", "compact", "fork", "STARTUP", " startup", "startup ",
                       "startup\nF1 resume.", ["startup"], {"source": "startup"}):
            with self.subTest(source=source):
                self.assertEqual(guidance(source=source), automatic.START_CONTEXT)

    def test_arabic_child_inventory_requires_an_unambiguous_scope(self):
        folder = self.checkout / "أمان"
        folder.mkdir(mode=0o700)
        (folder / "README.md").write_text("child", encoding="utf-8")
        project_registry.register("child-fixture", environ=self.env, apply=True,
                                  repository=ORIGIN, path=folder.name, aliases=[folder.name])
        result = automatic.classify("افحص أمان", folder, environ=self.env)
        self.assertEqual(result["path"], "local-read-only")
        self.assertEqual(result["evidence"]["metrics"]["files_scanned"], 1)
        for prompt, cwd in (("افحص أمان", self.checkout), ("افحص هذا المشروع", folder),
                            ("افحص المشروع التجريبي", self.checkout)):
            with self.subTest(prompt=prompt, cwd=cwd):
                refused = automatic.classify(prompt, cwd, environ=self.env)
                self.assertEqual(refused["status"], "needs-clarification")
                self.assertNotIn("evidence", refused)

    def pinned_parent(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.env["GAIE_HOME"] = str(pathlib.Path(private.name) / "private")
        origin = "https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub.git"
        self.git("remote", "set-url", "origin", origin)
        project_registry.register("gaie-hub", environ=self.env, apply=True, repository=origin,
                                  aliases=["المركز الهندسي"])
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.checkout, text=True).strip()
        self.env.update(GAIE_AUTOMATIC_HUB_ROOT=str(self.checkout), GAIE_AUTOMATIC_HUB_REVISION=head)
        (self.root / ".git").mkdir()  # Empty mount in a managed workspace.

    def parent_event(self, name="SessionStart", **fields):
        return automatic_hooks.context_from_event(
            {"hook_event_name": name, "cwd": str(self.root), **fields},
            environ=self.env, hub_root=self.checkout)

    def test_pinned_parent_lifecycle_and_explicit_audit(self):
        self.pinned_parent()
        for source, expected in (("startup", automatic.STARTUP_CONTEXT), ("resume", automatic_hooks.RESUME_CONTEXT)):
            output = self.parent_event(source=source)
            self.assertEqual(output["hookSpecificOutput"]["additionalContext"], expected)
        self.assertIsNone(self.parent_event(agent_id="child"))
        self.assertIsNone(self.parent_event("UserPromptSubmit", prompt="hello"))
        with mock.patch.object(automatic.gaie_inventory, "inventory", wraps=automatic.gaie_inventory.inventory) as scan:
            for text in ("افحص هذا المستودع", "Audit demo-project", "Upgrade gaie-hub", "Release gaie-hub"):
                result = self.parent_event("UserPromptSubmit", prompt=text)
                self.assertIn("Confirm", result["hookSpecificOutput"]["additionalContext"])
            scan.assert_not_called()
            for text in ("راجع مشروع المركز الهندسي الحالي", "Audit project gaie-hub for documentation"):
                routed = self.parent_event("UserPromptSubmit", prompt=text)
                context = routed["hookSpecificOutput"]["additionalContext"]
                self.assertIn("Verified Hub checkout: ./checkout/", context)
                self.assertIn("./checkout/skills/gaie-audit/SKILL.md", context)
                self.assertNotIn(str(self.root), context)
            scan.assert_not_called()
            output = self.parent_event("UserPromptSubmit", prompt="افحص المركز الهندسي")
            self.assertIn("Files observed:", output["hookSpecificOutput"]["additionalContext"])
            self.assertIn("./checkout/skills/gaie-audit/SKILL.md", output["hookSpecificOutput"]["additionalContext"])
            scan.assert_called_once_with(self.checkout, isolate_checkouts=True)

    def test_pinned_parent_rejects_invalid_scope(self):
        self.pinned_parent()
        for key in ("GAIE_AUTOMATIC_HUB_ROOT", "GAIE_AUTOMATIC_HUB_REVISION"):
            with mock.patch.dict(self.env, {key: "invalid"}):
                self.assertIsNone(self.parent_event())
        self.assertIsNone(self.parent_event(cwd=str(self.root.parent)))
        self.git("remote", "set-url", "origin", ORIGIN)
        self.assertIsNone(self.parent_event())
        self.git("remote", "set-url", "origin", "https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub.git")
        (self.root / ".git" / "HEAD").touch()
        self.assertIsNone(self.parent_event())

    def test_session_start_provides_bounded_guidance_only_in_registered_checkout(self):
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                event = {"hook_event_name": "SessionStart", "cwd": str(self.checkout), "source": source}
                run = self.run_hook(json.dumps(event), GAIE_AUTOMATIC_RECORD="1")
                self.assertEqual(run.returncode, 0, run.stderr)
                output = json.loads(run.stdout)["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "SessionStart")
                expected = automatic_hooks.RESUME_CONTEXT if source == "resume" else automatic.STARTUP_CONTEXT
                self.assertEqual(output["additionalContext"], expected)
                self.assertNotIn(str(self.checkout), run.stdout)
                for extra in ({"cwd": str(self.root)}, {"agent_id": "child"}):
                    ignored = self.run_hook(json.dumps({**event, **extra}), GAIE_AUTOMATIC_RECORD="1")
                    self.assertEqual(ignored.returncode, 0, ignored.stderr)
                    self.assertFalse(ignored.stdout.strip())
        self.assertFalse((self.home / "memory").exists())


@unittest.skipUnless(os.environ.get("GAIE_CODEX_NATIVE_TEST") == "1",
                     "Opt in to the installed Codex app-server verification")
class NativeCodexHookDiscoveryTests(unittest.TestCase):
    def test_host_discovers_both_handlers_and_keeps_unreviewed_hooks_untrusted(self):
        codex = shutil.which("codex")
        self.assertIsNotNone(codex, "Installed Codex CLI is required for this opt-in test")
        with tempfile.TemporaryDirectory(prefix="gaie-native-codex-") as temporary:
            base = pathlib.Path(temporary).resolve()
            profile = base / "codex"
            profile.mkdir(mode=0o700)
            env = {"HOME": str(base), "CODEX_HOME": str(profile), "PATH": os.environ["PATH"], "LANG": "C.UTF-8"}
            for arguments in (
                ("marketplace", "add", str(ROOT), "--json"),
                ("add", "gaie-universal@gaie-codex", "--json"),
            ):
                installed = subprocess.run(
                    [codex, "plugin", *arguments], cwd=base, env=env,
                    capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(installed.returncode, 0, installed.stderr)
            with subprocess.Popen(
                [codex, "app-server", "--listen", "stdio://"], cwd=base, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
            ) as app, selectors.DefaultSelector() as selector:
                try:
                    selector.register(app.stdout, selectors.EVENT_READ)

                    def request(message):
                        app.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
                        if "id" not in message:
                            return None
                        # Unbuffered pipe prevents the selector from missing a buffered reply.
                        for _ in range(20):
                            self.assertTrue(selector.select(timeout=5), "Codex app-server response timed out")
                            line = app.stdout.readline(65536)
                            self.assertTrue(line, "Codex app-server exited without a response")
                            reply = json.loads(line)
                            if reply.get("id") == message["id"]:
                                self.assertNotIn("error", reply)
                                return reply["result"]
                        self.fail("Codex app-server did not return the requested response")

                    startup = request({"method": "initialize", "id": 1, "params": {
                        "clientInfo": {"name": "gaie-hook-verification", "version": "0.1.0"},
                        "capabilities": {"experimentalApi": True},
                    }})
                    self.assertEqual(pathlib.Path(startup["codexHome"]), profile)
                    request({"method": "initialized"})
                    result = request({"method": "hooks/list", "id": 2, "params": {"cwds": [str(base)]}})
                    [workdir] = result["data"]
                    self.assertFalse(workdir["errors"])
                    self.assertEqual(
                        {hook["eventName"] for hook in workdir["hooks"]}, {"sessionStart", "userPromptSubmit"},
                    )
                    for hook in workdir["hooks"]:
                        self.assertEqual(hook["trustStatus"], "untrusted")
                        self.assertEqual(hook["source"], "plugin")
                        self.assertEqual(hook["pluginId"], "gaie-universal@gaie-codex")
                        self.assertIn("dispatch.py", hook["command"])
                        self.assertTrue(hook["enabled"])
                        self.assertRegex(hook["currentHash"], r"^sha256:[0-9a-f]{64}(?:/sha256:[0-9a-f]{64})?$")
                finally:
                    app.stdin.close()
                    if app.poll() is None:
                        app.terminate()
                        try:
                            app.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            app.kill()


if __name__ == "__main__":
    unittest.main()
