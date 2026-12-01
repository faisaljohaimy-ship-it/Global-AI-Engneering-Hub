"""Synthetic transport/evaluator tests: no account calls or paid inference."""

import copy
import io
import json
import multiprocessing
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from engineering_os import openrouter as gateway

NOW = 1800000000
KEY = "synthetic-" + "credential-for-test"


def response(status, data=None, headers=None, body=None):
    return gateway.Response(status, headers or {},
                            json.dumps(data).encode() if body is None else body)


def completion(model="synthetic/model-20260101", content="Synthetic answer"):
    return {"model": model, "choices": [{"finish_reason": "stop",
            "message": {"role": "assistant", "content": content}}]}


def _stall_without_network(pipe, *args):
    time.sleep(60)


def _metadata_without_network(pipe, *args):
    pipe.send((True, response(200, {"data": {"label": "synthetic", "is_free_tier": False}})))
    pipe.close()


class OpenRouterTests(unittest.TestCase):
    def setUp(self):
        self.environ = {gateway.CREDENTIAL_ENV: KEY}
        self.model = {"id": "primary", "provider": "gateway", "status": "PROJECT_VERIFIED",
                      "model_id": "synthetic/model-20260101", "revision": "a" * 40,
                      "credential_env": gateway.CREDENTIAL_ENV,
                      "reviews": {"license": "approved", "security": "approved", "commercial": "approved"},
                      "tasks": ["coding"], "max_complexity": 5, "context_tokens": 8192,
                      "pricing": {"input_per_million_usd": "1", "output_per_million_usd": "2",
                                  "verified_at": NOW}}
        self.registry = {"schema_version": 1, "evidence_max_age_seconds": 3600,
                         "models": [self.model]}
        self.receipt = {"revision": "a" * 40, "operational": True, "tested": True,
                        "project_verified": True, "at": NOW, "receipt_sha256": "b" * 64,
                        "quality": .9, "latency_ms": 100, "remaining_requests": 5,
                        "remaining_tokens": 10000, "permissions": ["source:read"],
                        "privacy": ["public"], "runtime_sha256": None,
                        "cost_approved": True, "free_allowance_verified": False}
        self.evidence = {"schema_version": 1, "project": "synthetic-project",
                         "models": {"primary": self.receipt}}
        self.request = {"project": "synthetic-project", "task": "coding", "complexity": 3,
                        "input_tokens": 1024, "output_tokens": 100, "privacy": "public",
                        "permissions": ["source:read"], "max_cost_usd": "0.01",
                        "min_quality": .8, "max_latency_ms": 1000}
        self.messages = [{"role": "user", "content": "Write a public greeting."}]
        self.policy = {"schema_version": 1, "project": "synthetic-project",
                       "candidates": [{"registry_id": "primary", "provider": "synthetic/region"}],
                       "max_attempts": 3, "request_timeout_seconds": 10, "deadline_seconds": 20}
        self.elapsed = 0
        self.loader = mock.Mock(side_effect=lambda: copy.deepcopy(self.evidence))
        self.admit = mock.Mock(return_value=True)
        self.transport = mock.Mock(return_value=response(200, completion()))
        self.sleeps = []

    def sleep(self, delay):
        self.elapsed += delay
        self.sleeps.append(delay)

    def complete(self, **overrides):
        options = {"admit": self.admit, "environ": self.environ,
                   "transport": self.transport, "clock": lambda: NOW + self.elapsed,
                   "monotonic": lambda: self.elapsed, "sleep": self.sleep}
        options.update(overrides)
        return gateway.complete(self.registry, self.request, self.loader,
                                self.messages, self.policy, **options)

    def alternate(self):
        model = dict(self.model, id="alternate", model_id="synthetic/alternate-20260101")
        self.registry["models"].append(model)
        self.evidence["models"]["alternate"] = copy.deepcopy(self.receipt)
        self.policy["candidates"].append({"registry_id": "alternate", "provider": "other/region"})

    def test_status_and_missing_credentials_never_call_network(self):
        with mock.patch("urllib.request.build_opener", side_effect=AssertionError("network")):
            self.assertFalse(gateway.connection_status(environ={})["credential_available"])
            self.assertEqual(gateway.connection_status(environ=self.environ)["provider_calls"], 0)
            self.assertEqual(gateway.verify_connection(environ={})["reason"], "credential_unavailable")
            self.assertEqual(self.complete(environ={})["provider_calls"], 0)
        self.transport.assert_not_called()

    def test_malformed_credential_cannot_inject_headers(self):
        for key in ["", " " * 12, "abcdefgh\nBad: yes", "quoted key", "é" * 12]:
            with self.subTest(key=key):
                result = gateway.verify_connection(environ={gateway.CREDENTIAL_ENV: key},
                                                   transport=self.transport)
                self.assertEqual(result["provider_calls"], 0)
        self.transport.assert_not_called()

    def test_authenticated_metadata_discards_sensitive_account_values(self):
        self.transport.return_value = response(200, {"data": {"label": KEY, "is_free_tier": False,
                                                              "limit_remaining": 99,
                                                              "usage": 12, "account_id": "private"}})
        result = gateway.verify_connection(environ=self.environ, transport=self.transport)
        self.assertTrue(result["authenticated_metadata"])
        self.assertFalse(result["inference_verified"])
        self.assertNotIn(KEY, json.dumps(result))
        self.assertNotIn("limit_remaining", json.dumps(result))
        method, url, headers, body, timeout = self.transport.call_args.args
        self.assertEqual((method, url, body), ("GET", gateway.KEY_URL, None))
        self.assertEqual(headers["Authorization"], "Bearer " + KEY)

    def test_key_metadata_requires_documented_boolean_and_no_embedded_error(self):
        for data in [{}, {"is_free_tier": None}, {"is_free_tier": 0},
                     {"is_free_tier": "true"}, {"is_free_tier": True, "error": {}},
                     {"is_free_tier": False, "error": {"code": 401}}]:
            self.transport.return_value = response(200, {"data": data})
            with self.subTest(data=data):
                result = gateway.verify_connection(environ=self.environ, transport=self.transport)
                self.assertEqual(result["reason"], "invalid_metadata_response")
                self.assertFalse(result.get("authenticated_metadata", False))
        for free_tier in [True, False]:
            self.transport.return_value = response(200, {"data": {"is_free_tier": free_tier}})
            result = gateway.verify_connection(environ=self.environ, transport=self.transport)
            self.assertTrue(result["authenticated_metadata"])
            self.assertFalse(result["inference_verified"])
            self.assertFalse(result["quota_reserved"])

    def test_boolean_schema_versions_cannot_enter_adapter(self):
        for document in [self.policy, self.registry, self.evidence]:
            document["schema_version"] = True
            result = self.complete()
            self.assertEqual(result["status"], "blocked")
            document["schema_version"] = 1
        self.transport.assert_not_called()

    def test_redirects_are_terminal_and_default_transport_disables_following(self):
        self.transport.return_value = response(307, {}, {"Location": "https://untrusted.invalid/key"})
        self.assertEqual(gateway.verify_connection(environ=self.environ,
                         transport=self.transport)["reason"], "redirect_refused")
        self.transport.reset_mock()
        self.assertEqual(self.complete()["reason"], "redirect_refused")
        self.assertEqual(self.transport.call_count, 1)
        self.assertIsNone(gateway._NoRedirect().redirect_request(None, None, 307, "", {}, "https://elsewhere.invalid"))
        with self.assertRaises(ValueError):
            gateway._transport("GET", "https://elsewhere.invalid", {}, None, 1)

    def test_default_transport_cancels_stalled_worker_without_network(self):
        before = {child.pid for child in multiprocessing.active_children()}
        start = time.monotonic()
        with mock.patch.object(gateway, "_transport_worker", _stall_without_network):
            with self.assertRaises(TimeoutError):
                gateway._transport("GET", gateway.KEY_URL, {}, None, .15)
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual({child.pid for child in multiprocessing.active_children()}, before)

    def test_default_transport_private_pipe_returns_bounded_response(self):
        with mock.patch.object(gateway, "_transport_worker", _metadata_without_network):
            result = gateway._transport("GET", gateway.KEY_URL,
                                        {"Authorization": "Bearer " + KEY}, None, 2)
        self.assertEqual(result.status, 200)

    def test_provider_family_without_endpoint_suffix_is_refused(self):
        for provider in ["openai", "google-vertex", "provider//region", "provider/../region"]:
            self.policy["candidates"][0]["provider"] = provider
            self.assertEqual(self.complete()["reason"], "invalid_configuration")
        self.transport.assert_not_called()

    def test_success_is_explicit_single_model_single_provider_and_text_only(self):
        result = self.complete()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["content"], "Synthetic answer")
        self.assertFalse(result["quota_reserved"])
        method, url, headers, raw, timeout = self.transport.call_args.args
        self.assertEqual((method, url), ("POST", gateway.CHAT_URL))
        payload = json.loads(raw)
        self.assertNotIn("models", payload)
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["model"], self.model["model_id"])
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["max_tokens"], 100)
        self.assertEqual(payload["provider"], {"only": ["synthetic/region"], "order": ["synthetic/region"],
                         "allow_fallbacks": False, "require_parameters": True, "data_collection": "deny",
                         "zdr": True, "max_price": {"prompt": 1, "completion": 2, "request": 0, "image": 0}})
        admission = self.admit.call_args.args[0]
        self.assertEqual(admission["project"], self.request["project"])
        self.assertEqual(len(admission["prompt_sha256"]), 64)
        self.assertNotIn("Write a public greeting", json.dumps(admission))
        self.assertNotIn(KEY, json.dumps(result))

    def test_host_must_admit_each_attempt_and_denial_is_terminal(self):
        self.assertEqual(self.complete(admit=None)["reason"], "trusted_host_admission_required")
        self.admit.return_value = False
        self.assertEqual(self.complete()["reason"], "host_admission_denied")
        self.transport.assert_not_called()

    def test_selection_blocks_stale_budget_permission_and_unverified_models(self):
        cases = [(self.receipt, "at", NOW - 3601), (self.request, "max_cost_usd", "0"),
                 (self.receipt, "permissions", []), (self.receipt, "remaining_requests", 0),
                 (self.model, "status", "DISCOVERED"), (self.receipt, "cost_approved", False)]
        for target, field, value in cases:
            original = target[field]
            target[field] = value
            with self.subTest(field=field):
                self.assertEqual(self.complete()["reason"], "model_ineligible")
            target[field] = original
        self.transport.assert_not_called()
        self.admit.assert_not_called()

    def test_nonpublic_data_wrong_project_and_non_gateway_are_blocked(self):
        self.request["privacy"] = "confidential"
        self.assertEqual(self.complete()["reason"], "public_text_only")
        self.request["privacy"] = "public"
        self.policy["project"] = "another-project"
        self.assertEqual(self.complete()["reason"], "invalid_configuration")
        self.policy["project"] = self.request["project"]
        self.model["provider"] = "openai"
        self.assertEqual(self.complete()["reason"], "unapproved_gateway_candidate")
        self.transport.assert_not_called()

    def test_tokens_messages_and_credential_echo_have_bounds(self):
        self.request["input_tokens"] = 1
        self.assertEqual(self.complete()["reason"], "invalid_configuration")
        self.request["input_tokens"] = 1024
        self.messages[0]["tool_calls"] = [{"function": "bad"}]
        self.assertEqual(self.complete()["reason"], "invalid_configuration")
        self.messages = [{"role": "user", "content": KEY}]
        self.assertEqual(self.complete()["reason"], "invalid_configuration")
        self.transport.assert_not_called()

    def test_transient_failure_rechecks_evidence_and_admission_for_alternate(self):
        self.alternate()
        self.transport.side_effect = [response(503, {"error": {"code": 503, "message": "Overloaded"}}),
                                      response(200, completion("synthetic/alternate-20260101"))]
        result = self.complete()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["provider_calls"], 2)
        self.assertEqual((self.loader.call_count, self.admit.call_count), (2, 2))
        self.assertEqual(json.loads(self.transport.call_args.args[3])["provider"]["only"], ["other/region"])
        self.assertEqual(self.sleeps, [.5])

    def test_expired_evidence_between_attempts_blocks_fallback(self):
        self.alternate()
        self.evidence["models"]["alternate"]["at"] = NOW - 3600
        self.transport.return_value = response(429, {"error": {"code": 429, "message": "Rate limit"}})
        result = self.complete()
        self.assertEqual(result["reason"], "model_ineligible")
        self.assertEqual(self.transport.call_count, 1)

    def test_auth_budget_permission_and_server_errors_do_not_fallback(self):
        for status in [400, 401, 402, 403, 404, 408, 500, 502, 504]:
            self.transport.reset_mock()
            self.transport.return_value = response(status, {"error": {"code": status, "message": KEY}})
            with self.subTest(status=status):
                result = self.complete()
                self.assertEqual(result["reason"], "terminal_http_error")
                self.assertEqual(self.transport.call_count, 1)
                self.assertNotIn(KEY, json.dumps(result))

    def test_http200_errors_partial_refusal_and_tools_are_terminal(self):
        cases = [{"error": {"code": 503, "message": "Transient"}},
                 dict(completion(), error={"code": 503}),
                 {"choices": [{"error": {"code": 503}, "message": {"content": "partial"}}]}]
        for field, value in [("finish_reason", "length"), ("finish_reason", "content_filter")]:
            data = completion()
            data["choices"][0][field] = value
            cases.append(data)
        for field, value in [("refusal", "Refused"), ("tool_calls", [{"id": "one"}])]:
            data = completion()
            data["choices"][0]["message"][field] = value
            cases.append(data)
        cases.append(completion("unexpected/model-20260101"))
        for data in cases:
            self.transport.reset_mock()
            self.transport.return_value = response(200, data)
            with self.subTest(data=data):
                result = self.complete()
                self.assertEqual(result["status"], "blocked")
                self.assertNotIn("content", result)
                self.assertEqual(self.transport.call_count, 1)

    def test_malformed_completion_fields_are_terminal_without_alternate(self):
        self.alternate()
        cases = []
        for value in [None, False, 0, 1.5, [], {}]:
            data = completion()
            data["choices"][0]["finish_reason"] = value
            cases.append(("finish_reason", value, data))
        data = completion()
        del data["choices"][0]["finish_reason"]
        cases.append(("finish_reason_missing", None, data))
        for value in [None, False, 0, "", [], {}, {"code": 503}]:
            data = completion()
            data["choices"][0]["message"]["error"] = value
            cases.append(("message.error", value, data))
        for field, value, data in cases:
            with self.subTest(field=field, value=value):
                self.loader.reset_mock()
                self.admit.reset_mock()
                self.transport.reset_mock(side_effect=True)
                self.sleeps.clear()
                self.transport.side_effect = [
                    response(200, data),
                    response(200, completion("synthetic/alternate-20260101"))]
                result = self.complete()
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["reason"], "partial_or_failed_completion")
                self.assertNotIn("content", result)
                self.assertEqual(result["provider_calls"], 1)
                self.assertEqual(result["attempts"], [{"candidate": "primary", "attempt": 1}])
                self.loader.assert_called_once()
                self.admit.assert_called_once()
                self.transport.assert_called_once()
                self.assertEqual(self.transport.call_args.args[0], "POST")
                self.assertEqual(self.sleeps, [])

    def test_ambiguous_post_timeout_or_bad_json_is_never_replayed(self):
        self.transport.side_effect = TimeoutError(KEY)
        result = self.complete()
        self.assertEqual(result["status"], "outcome_unknown")
        self.assertNotIn(KEY, json.dumps(result))
        self.assertEqual(self.transport.call_count, 1)
        self.transport.reset_mock(side_effect=True)
        self.transport.return_value = response(200, body=b'{"choices": [')
        self.assertEqual(self.complete()["status"], "outcome_unknown")
        self.assertEqual(self.transport.call_count, 1)

    def test_retry_requires_definite_content_free_transient_error(self):
        for data in [{"error": {"code": 503, "message": "moderation refused"}},
                     {"error": {"code": 503, "message": "quota exhausted"}},
                     {"error": {"code": 503}, "choices": [completion()["choices"][0]]},
                     {"error": {"code": 403}}, {"error": {"code": "503"}}]:
            self.transport.reset_mock()
            self.transport.return_value = response(503, data)
            self.assertEqual(self.complete()["reason"], "nonretryable_provider_error")
            self.assertEqual(self.transport.call_count, 1)

    def test_upstream_denial_cannot_hide_under_transient_http_status(self):
        self.alternate()
        cases = []
        for status in [429, 503]:
            for code in [401, "401", 402, "402", 403, "403"]:
                cases.append((status, {"provider_code": code}))
                cases.append((status, {"error_type": "rate_limit_exceeded" if status == 429
                                      else "provider_overloaded", "provider_code": code}))
            for error_type in ["authentication", "permission_denied", "payment_required",
                               "token_limit_exceeded", "safety_violation", "content_policy_violation",
                               "refusal", "provider_unavailable", "unrecognized_type"]:
                cases.append((status, {"error_type": error_type}))
        for status, metadata in cases:
            self.transport.reset_mock()
            self.transport.side_effect = [response(status, {"error": {
                "code": status, "message": "Upstream failure", "metadata": metadata}}),
                response(200, completion("synthetic/alternate-20260101"))]
            with self.subTest(status=status, metadata=metadata):
                result = self.complete()
                self.assertEqual(result["reason"], "nonretryable_provider_error")
                self.assertEqual(result["provider_calls"], 1)
                self.assertEqual(self.transport.call_count, 1)

    def test_canonical_transient_metadata_has_a_narrow_valid_path(self):
        self.alternate()
        cases = [(429, {"error_type": "rate_limit_exceeded"}),
                 (429, {"error_type": "rate_limit_exceeded", "provider_code": "rate_limited"}),
                 (429, {"error_type": "rate_limit_exceeded", "provider_code": 429}),
                 (429, {"error_type": "rate_limit_exceeded", "provider_code": "429"}),
                 (503, {"error_type": "provider_overloaded"}),
                 (503, {"error_type": "provider_overloaded", "provider_code": 503}),
                 (503, {"error_type": "provider_overloaded", "provider_code": "503"})]
        for status, metadata in cases:
            self.transport.reset_mock()
            self.transport.side_effect = [response(status, {"error": {
                "code": status, "message": "Temporarily unavailable", "metadata": metadata}},
                {"Retry-After": "1"}), response(200, completion("synthetic/alternate-20260101"))]
            with self.subTest(status=status, metadata=metadata):
                result = self.complete()
                self.assertEqual(result["status"], "completed")
                self.assertEqual(self.transport.call_count, 2)
                self.assertEqual(self.sleeps[-1], 1)

    def test_ambiguous_contradictory_or_raw_metadata_is_terminal(self):
        cases = [{}, None, [], "rate_limit_exceeded",
                 {"provider_code": 503}, {"error_type": "rate_limit_exceeded"},
                 {"error_type": "provider_overloaded", "provider_code": 429},
                 {"error_type": "provider_overloaded", "provider_code": "429"},
                 {"error_type": "provider_overloaded", "provider_code": True},
                 {"error_type": "provider_overloaded", "provider_code": "unknown"},
                 {"error_type": "provider_overloaded", "raw": "opaque"},
                 {"error_type": "provider_overloaded", "nested": {"status": 403}}]
        for metadata in cases:
            self.transport.reset_mock()
            self.transport.return_value = response(503, {"error": {
                "code": 503, "message": "Upstream failure", "metadata": metadata}})
            with self.subTest(metadata=metadata):
                self.assertEqual(self.complete()["reason"], "nonretryable_provider_error")
                self.assertEqual(self.transport.call_count, 1)
        for extra in [{"error_type": "safety_violation"}, {"provider_code": "403"},
                      {"type": "payment_required"}]:
            self.transport.return_value = response(503, {"error": dict(code=503, **extra)})
            self.assertEqual(self.complete()["reason"], "nonretryable_provider_error")

    def test_attempts_and_retry_after_are_bounded_by_total_deadline(self):
        self.transport.return_value = response(429, {"error": {"code": 429, "message": "Busy"}})
        result = self.complete()
        self.assertEqual(result["reason"], "attempt_limit_reached")
        self.assertEqual(result["provider_calls"], 3)
        self.transport.reset_mock()
        self.transport.return_value = response(503, {"error": {"code": 503}}, {"Retry-After": "61"})
        self.assertEqual(self.complete()["reason"], "retry_exceeds_deadline")
        self.assertEqual(self.transport.call_count, 1)
        self.transport.reset_mock()
        self.transport.return_value = response(503, {"error": {"code": 503}}, {"Retry-After": "-1"})
        self.assertEqual(self.complete()["reason"], "invalid_retry_after")

    def test_retry_after_wait_and_admission_deadline_are_enforced(self):
        self.transport.side_effect = [response(503, {"error": {"code": 503}}, {"Retry-After": "2"}),
                                      response(200, completion())]
        self.assertEqual(self.complete()["status"], "completed")
        self.assertEqual(self.sleeps, [2])
        self.transport.reset_mock(side_effect=True)
        def late_admission(metadata):
            self.elapsed += 21
            return True
        self.admit.side_effect = late_admission
        self.assertEqual(self.complete()["reason"], "deadline_exceeded")
        self.transport.assert_not_called()

    def test_callbacks_cannot_mutate_admitted_request(self):
        def admission(metadata):
            self.messages[0]["content"] = "changed after selection"
            self.model["model_id"] = "wrong/model-20260101"
            metadata["selection"]["model_id"] = "wrong/other-20260101"
            return True
        self.admit.side_effect = admission
        self.assertEqual(self.complete()["status"], "completed")
        sent = json.loads(self.transport.call_args.args[3])
        self.assertEqual(sent["messages"][0]["content"], "Write a public greeting.")
        self.assertEqual(sent["model"], "synthetic/model-20260101")

    def test_secret_echo_and_oversized_response_never_leave_adapter(self):
        self.transport.return_value = response(200, completion(content=KEY))
        result = self.complete()
        self.assertEqual(result["reason"], "credential_echo_refused")
        self.assertNotIn(KEY, json.dumps(result))
        self.transport.return_value = response(200, body=b"x" * (gateway.MAX_RESPONSE_BYTES + 1))
        self.assertEqual(self.complete()["status"], "outcome_unknown")

    def test_cli_status_is_offline_and_contains_no_key(self):
        stream = io.StringIO()
        with mock.patch.dict("os.environ", self.environ, clear=True), redirect_stdout(stream):
            self.assertEqual(gateway.main(["status"]), 0)
        output = stream.getvalue()
        self.assertNotIn(KEY, output)
        self.assertFalse(json.loads(output)["authenticated_metadata"])


if __name__ == "__main__":
    unittest.main()
