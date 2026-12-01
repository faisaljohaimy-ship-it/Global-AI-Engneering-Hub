"""Offline security checks for the exported n8n metadata-only workflow.

No n8n runtime, credentials, HTTP calls or provider generation are used.
"""

import json
import pathlib
import shutil
import subprocess
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "integrations/n8n/openrouter-verify.workflow.json"
NODE = shutil.which("node")


class OpenRouterWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
        cls.nodes = {node["type"]: node for node in cls.workflow["nodes"]}
        cls.http = cls.nodes["n8n-nodes-base.httpRequest"]
        cls.output = cls.nodes["n8n-nodes-base.set"]

    def sanitize(self, fixtures):
        if NODE is None:
            self.skipTest("Node.js is required to execute the saved output expression")
        script = """
const fs = require('node:fs');
const vm = require('node:vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = input.fixtures.map(value => {
  const output = {};
  for (const field of input.fields) {
    const source = field.value;
    output[field.name] = typeof source === 'string' && source.startsWith('={{')
      ? vm.runInNewContext('(' + source.slice(3, -2) + ')', {$json: value}, {timeout: 250})
      : source;
  }
  return output;
});
process.stdout.write(JSON.stringify(results));
"""
        process = subprocess.run(
            [NODE, "-e", script],
            input=json.dumps({
                "fixtures": fixtures,
                "fields": self.output["parameters"]["assignments"]["assignments"],
            }),
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
        )
        return json.loads(process.stdout)

    def test_only_manual_read_and_sanitizer_are_connected(self):
        workflow = self.workflow
        self.assertIs(workflow["active"], False)
        self.assertEqual(set(self.nodes), {
            "n8n-nodes-base.manualTrigger",
            "n8n-nodes-base.httpRequest",
            "n8n-nodes-base.set",
        })
        self.assertEqual(len(workflow["nodes"]), 3)
        names = [node["name"] for node in workflow["nodes"]]
        self.assertEqual(len(set(names)), 3)
        self.assertEqual(len({node["id"] for node in workflow["nodes"]}), 3)
        self.assertEqual(workflow["connections"], {
            names[0]: {"main": [[{"node": names[1], "type": "main", "index": 0}]]},
            names[1]: {"main": [[{"node": names[2], "type": "main", "index": 0}]]},
        })
        self.assertEqual(workflow.get("pinData"), {})

    def test_fixed_endpoint_reuses_predefined_credential_without_export(self):
        parameters = self.http["parameters"]
        self.assertEqual(parameters["method"], "GET")
        self.assertEqual(parameters["url"], "https://openrouter.ai/api/v1/key")
        self.assertEqual(parameters["authentication"], "predefinedCredentialType")
        self.assertEqual(parameters["nodeCredentialType"], "openRouterApi")
        self.assertFalse(parameters.get("sendBody", False))
        self.assertFalse(parameters.get("sendHeaders", False))
        for node in self.workflow["nodes"]:
            self.assertNotIn("credentials", node)
        rendered = json.dumps(self.workflow).lower()
        for forbidden in ["$credentials", "bearer ", "api_key", "apikey", "chat/completions"]:
            self.assertNotIn(forbidden, rendered)

    def test_redirect_retry_and_timeout_boundaries(self):
        options = self.http["parameters"]["options"]
        self.assertIs(options["redirect"]["redirect"]["followRedirects"], False)
        self.assertEqual(options["redirect"]["redirect"]["maxRedirects"], 0)
        self.assertIs(options["sendCredentialsOnCrossOriginRedirect"], False)
        self.assertEqual(options["timeout"], 10000)
        self.assertIs(self.http["retryOnFail"], False)
        self.assertIs(self.http["executeOnce"], True)
        self.assertEqual(self.http["onError"], "continueRegularOutput")
        response = options["response"]["response"]
        self.assertIs(response["neverError"], True)
        self.assertIs(response["fullResponse"], True)
        self.assertEqual(response["responseFormat"], "json")
        self.assertEqual(self.workflow["settings"]["executionTimeout"], 20)

    def test_execution_payload_saving_is_disabled(self):
        settings = self.workflow["settings"]
        self.assertEqual(settings["saveDataErrorExecution"], "none")
        self.assertEqual(settings["saveDataSuccessExecution"], "none")
        self.assertIs(settings["saveManualExecutions"], False)
        self.assertIs(settings["saveExecutionProgress"], False)
        self.assertNotIn("errorWorkflow", settings)
        self.assertIs(self.output["parameters"]["includeOtherFields"], False)
        self.assertFalse(self.output["parameters"]["options"].get("includeBinary", False))

    def test_valid_metadata_returns_only_sanitized_connection_evidence(self):
        fixtures = [{
            "statusCode": 200,
            "headers": {"x-private": "PRIVATE_HEADER"},
            "body": {"data": {
                "is_free_tier": free,
                "label": "PRIVATE_LABEL",
                "account_id": "PRIVATE_ACCOUNT",
                "limit_remaining": 100,
                "usage": 23,
            }},
        } for free in [True, False]]
        expected = {
            "provider": "openrouter",
            "check": "authenticated-key-metadata",
            "status": "verified",
            "inference_verified": False,
        }
        self.assertEqual(self.sanitize(fixtures), [expected, expected])

    def test_denial_redirect_and_malformed_metadata_never_verify(self):
        valid_body = {"data": {"is_free_tier": True}}
        fixtures = [
            {"statusCode": status, "body": valid_body}
            for status in [301, 302, 400, 401, 402, 403, 429, 500, 503, "200", True]
        ]
        fixtures += [
            {"statusCode": 200, "body": body}
            for body in [None, "bad", [], {}, {"data": []}, {"data": {}},
                         {"data": {"is_free_tier": "true"}},
                         {"error": {"message": "PRIVATE_ERROR"}, **valid_body}]
        ]
        fixtures += [{}, {"error": "PRIVATE_TRANSPORT_ERROR"}]
        results = self.sanitize(fixtures)
        self.assertTrue(all(result["status"] == "failed" for result in results))
        self.assertTrue(all(result["inference_verified"] is False for result in results))
        self.assertNotIn("PRIVATE_", json.dumps(results))

    def test_nested_error_presence_never_verifies_even_when_falsy(self):
        fixtures = [
            {"statusCode": 200, "body": {"data": {
                "is_free_tier": free,
                "error": error,
            }}}
            for free in [True, False]
            for error in [None, False, 0, "", {},
                          {"code": 401, "message": "PRIVATE_NESTED_ERROR"}]
        ]
        expected = {
            "provider": "openrouter",
            "check": "authenticated-key-metadata",
            "status": "failed",
            "inference_verified": False,
        }
        self.assertEqual(self.sanitize(fixtures), [expected] * len(fixtures))

    def test_duplicate_read_results_do_not_claim_exactly_once_inference(self):
        fixture = {"statusCode": 200, "body": {"data": {"is_free_tier": True}}}
        results = self.sanitize([fixture, fixture])
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(results), 2)
        self.assertIs(results[0]["inference_verified"], False)


if __name__ == "__main__":
    unittest.main()
