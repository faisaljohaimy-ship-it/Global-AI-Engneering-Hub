import copy
import importlib.metadata
import json
import unittest
from unittest import mock

from engineering_os import toolchain


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((toolchain.ROOT / "integrations/ACCELERATION.json").read_text())

    def test_inventory_never_executes_or_contacts_a_provider(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("no execution")), mock.patch("socket.socket", side_effect=AssertionError("no network")):
            report = toolchain.readiness(self.manifest, which=lambda _: "/private/tool", package_version=lambda _: "fixture-version")
        self.assertEqual((report["tool_executions"], report["provider_calls"], report["installations"]), (0, 0, 0))
        self.assertFalse(report["automatic_fallback_enabled"])
        self.assertNotIn("/private/tool", json.dumps(report))
        self.assertTrue(all(row["project_verified"] is False for row in report["tools"]))

    def test_missing_tool_stays_missing_and_service_stays_unverified(self):
        def missing(_):
            raise importlib.metadata.PackageNotFoundError
        report = toolchain.readiness(self.manifest, which=lambda _: None, package_version=missing)
        by_id = {row["id"]: row for row in report["tools"]}
        self.assertEqual(by_id["aider"]["presence"], "not-found")
        self.assertEqual(by_id["openrouter"]["presence"], "requires-host-verification")
        self.assertEqual(by_id["litellm"]["presence"], "not-found")

    def test_capability_limits_probes_to_its_own_options(self):
        seen = []
        report = toolchain.readiness(self.manifest, capability="coding", which=lambda item: seen.append(item), package_version=lambda _: "0")
        expected = {report["capabilities"][0]["primary"], *report["capabilities"][0]["alternates"]}
        self.assertEqual({row["id"] for row in report["tools"]}, expected)
        self.assertNotIn("ffmpeg", seen)
        with self.assertRaises(ValueError):
            toolchain.readiness(self.manifest, capability="unregistered")

    def test_no_arbitrary_paths_commands_or_credential_fields(self):
        for patch in ({"probe": "/tmp/tool"}, {"probe": "tool --version"}, {"command": "do-something"}, {"api_key": "synthetic"}):
            value = copy.deepcopy(self.manifest)
            binary = next(row for row in value["tools"] if row["kind"] == "binary")
            binary.update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                toolchain.readiness(value)

    def test_unknown_or_duplicate_alternate_is_rejected(self):
        for alternate in ["unknown", self.manifest["capabilities"][0]["primary"], []]:
            value = copy.deepcopy(self.manifest)
            value["capabilities"][0]["alternates"].append(alternate)
            with self.subTest(alternate=alternate), self.assertRaises(ValueError):
                toolchain.validate(value)

    def test_source_credentials_parameters_and_invalid_versions_are_rejected(self):
        # Construct the synthetic userinfo fixture; no credential-shaped URL is tracked.
        userinfo_url = "https://" + "fixture-user:fixture-value" + "@example.com"
        for source in [userinfo_url, "https://example.com?token=private", "https://example.com/#private", "https://", "https://example.com/\nprivate", "https://example.com:invalid", "https://example%2fprivate.com"]:
            value = copy.deepcopy(self.manifest)
            value["tools"][0]["source"] = source
            with self.subTest(source=source), self.assertRaises(ValueError):
                toolchain.readiness(value)
        for version in [True, "1", 1.0]:
            value = copy.deepcopy(self.manifest)
            value["schema_version"] = version
            with self.subTest(version=version), self.assertRaises(ValueError):
                toolchain.validate(value)

    def test_hub_cli_preserves_read_only_contract(self):
        import contextlib
        import io
        import sys
        import hub
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["hub.py", "toolchain", "--capability", "coding"]), contextlib.redirect_stdout(output), mock.patch("socket.socket", side_effect=AssertionError("no network")):
            hub.main()
        self.assertEqual(json.loads(output.getvalue())["tool_executions"], 0)


if __name__ == "__main__":
    unittest.main()
