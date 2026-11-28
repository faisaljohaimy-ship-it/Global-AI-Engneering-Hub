"""Exercise the guarded local MCP boundary without a provider or real credential."""

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import tomllib
from types import SimpleNamespace
import unittest
from unittest import mock


INTEGRATION = Path(__file__).resolve().parents[2] / "integrations/context7-codex"
SPEC = importlib.util.spec_from_file_location("gaie_codex_guarded_context7", INTEGRATION / "guarded.py")
guarded = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guarded)


class GuardedContext7Tests(unittest.TestCase):
    def setUp(self):
        self.surface = {"serverInfo": {"name": "synthetic-documentation"}}
        self.client = mock.Mock()
        self.client.call.side_effect = [
            ("Context7-compatible library ID: /public/fastapi\nContext7-compatible library ID: /public/fixture-project", False),
            ("Synthetic documentation", False),
        ]
        self.probe = SimpleNamespace(
            Client=mock.Mock(return_value=self.client),
            PROTOCOL="2025-06-18",
            LIBRARY_ID=re.compile(r"Context7-compatible library ID:\s*(/[\w.\-]+/[\w.\-/]+)"),
            canonical=lambda data: json.dumps(data, sort_keys=True),
            digest=lambda value: hashlib.sha256(value.encode()).hexdigest(),
            collect_surface=mock.Mock(return_value=self.surface),
            guard=SimpleNamespace(project_names=lambda: {"fixture-project"}, check=self.check),
        )
        self.lookup = guarded.Lookup(self.probe, self.probe.digest(self.probe.canonical(self.surface)))

    @staticmethod
    def check(args, names):
        return ["blocked"] if any(not isinstance(value, str) or value in names or "{" in value
                                  for value in args.values()) else []

    def resolve(self, query="How do dependencies work?"):
        return self.lookup.call({"name": "resolve-library-id", "arguments": {
            "libraryName": "FastAPI", "query": query,
        }})

    def query(self, library_id):
        return self.lookup.call({"name": "query-docs", "arguments": {
            "libraryId": library_id, "query": "How do dependencies work?",
        }})

    def test_profile_is_disabled_and_nominates_only_the_guarded_process(self):
        settings = tomllib.loads((INTEGRATION / "guarded-config.toml").read_text())["mcp_servers"]["context7"]
        self.assertFalse(settings["enabled"])
        self.assertNotIn("url", settings)
        self.assertEqual(settings["enabled_tools"], ["resolve-library-id", "query-docs"])
        self.assertEqual(settings["default_tools_approval_mode"], "prompt")
        self.assertNotIn("tools", settings)
        self.assertTrue(settings["args"][-1].endswith("/context7-codex/guarded.py"))
        self.assertEqual(set(settings["env_vars"]), {guarded.FREE_TIER, guarded.CREDENTIAL_ENV, "GAIE_HOME"})

    def test_local_discovery_has_no_remote_instructions_resources_or_egress(self):
        initial = guarded.dispatch({"method": "initialize"}, self.lookup)
        self.assertEqual(initial["capabilities"], {"tools": {}})
        self.assertNotIn("instructions", initial)
        tools = guarded.dispatch({"method": "tools/list"}, self.lookup)["tools"]
        self.assertEqual([row["name"] for row in tools], ["resolve-library-id", "query-docs"])
        with self.assertRaises(guarded.Refused):
            guarded.dispatch({"method": "resources/read"}, self.lookup)
        self.probe.Client.assert_not_called()

    def test_refuses_private_or_unresolved_inputs_without_connecting(self):
        with self.assertRaises(guarded.Refused):
            self.resolve("synthetic source code {placeholder}")
        with self.assertRaises(guarded.Refused):
            self.query("/private/project")
        with self.assertRaises(guarded.Refused):
            self.lookup.call({"name": "query-docs", "arguments": {"libraryName": "FastAPI"}})
        self.probe.Client.assert_not_called()

    def test_surface_drift_refuses_before_any_documentation_request(self):
        self.probe.collect_surface.return_value = {"serverInfo": {"name": "changed"}}
        with self.assertRaisesRegex(guarded.Refused, "surface requires review"):
            self.resolve()
        self.client.call.assert_not_called()

    def test_remote_collector_cannot_read_an_unreviewed_resource(self):
        self.probe.collect_surface.side_effect = lambda reader, initial: reader.request(
            "resources/read", {"uri": "skill://fixture/unreviewed"}
        )
        with self.assertRaisesRegex(guarded.Refused, "resource requires review"):
            self.resolve()
        self.assertEqual([request.args[0] for request in self.client.request.call_args_list], ["initialize"])
        self.client.call.assert_not_called()

    def test_refuses_oversized_documentation_text(self):
        self.client.call.side_effect = None
        self.client.call.return_value = ("".ljust(guarded.MAX_TEXT + 1, "x"), False)
        with self.assertRaises(guarded.Refused):
            self.resolve()
        self.assertFalse(self.lookup.library_ids)

    def test_resolve_then_query_uses_one_reviewed_connection_and_public_id(self):
        self.assertIn("External documentation reference", self.resolve()["content"][0]["text"])
        with self.assertRaises(guarded.Refused):
            self.query("/public/fixture-project")
        with self.assertRaises(guarded.Refused):
            self.query("/public/unresolved")
        self.assertIn("Synthetic documentation", self.query("/public/fastapi")["content"][0]["text"])
        self.probe.Client.assert_called_once_with(guarded.ENDPOINT, timeout=8)
        self.assertEqual([row.args[0] for row in self.client.call.call_args_list],
                         ["resolve-library-id", "query-docs"])

    def test_protocol_returns_fixed_error_without_remote_or_input_values(self):
        self.client.request.side_effect = RuntimeError("external details must not be forwarded")
        stream = io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
                            b'{"name":"resolve-library-id","arguments":{"libraryName":"FastAPI","query":"Docs"}}}\n')
        output = io.StringIO()
        self.assertEqual(guarded.serve(self.lookup, stream, output), 0)
        self.assertEqual(json.loads(output.getvalue()), {"jsonrpc": "2.0", "id": 1,
                         "error": {"code": -32000, "message": "Context7 request refused or unavailable."}})

    def test_malformed_id_is_not_echoed(self):
        stream = io.BytesIO(b'{"jsonrpc":"2.0","id":{"private":"synthetic"},"method":"ping"}\n')
        output = io.StringIO()
        self.assertEqual(guarded.serve(self.lookup, stream, output), 0)
        self.assertIsNone(json.loads(output.getvalue())["id"])

    def test_startup_requires_explicit_codex_binding_and_shared_approval(self):
        with mock.patch.dict("os.environ", {guarded.FREE_TIER: "1", "CONTEXT7_API_KEY": "example-token-value"},
                             clear=True), mock.patch.object(guarded, "_shared", return_value=(self.probe, "unused", ())), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(guarded.main(), 2)
        with mock.patch.object(guarded, "_shared", side_effect=FileNotFoundError), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(guarded.main(), 2)
        self.probe.Client.assert_not_called()

    def test_pending_owner_decisions_refuse_before_loading_local_client(self):
        approved = {"status": "approved", "reference": "fixture decision"}
        for decision in ("F2", "F4"):
            decisions = dict.fromkeys(("F2", "F4"), approved)
            decisions[decision] = {"status": "pending", "reference": None}
            policy = {"hosted_activation": {"status": "approved", "decisions": decisions}}
            with self.subTest(decision=decision), mock.patch.object(guarded, "_json", return_value=policy) as read:
                with self.assertRaisesRegex(guarded.Refused, "approval is pending"):
                    guarded._shared(INTEGRATION)
                read.assert_called_once_with(INTEGRATION, "governance/policies/context7.json")


if __name__ == "__main__":
    unittest.main()
