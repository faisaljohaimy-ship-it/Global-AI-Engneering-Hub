"""Explicit OpenRouter gateway; discovery and model selection remain offline.

Only the key metadata endpoint is exposed by the CLI. Text generation requires
fresh project evidence and a trusted host admission callback on EVERY attempt.
That callback owns atomic quota/cost reservations; this module has no quota store.
It must retain a reservation after an unknown outcome. No tools are executed.

Provider policy fields request upstream filtering, not a retention guarantee.
No native Codex/Claude session, API balance, or paid authority is inferred here.
"""

import argparse
import copy
import decimal
import email.utils
import hashlib
import json
import math
import multiprocessing
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .model_router import RoutingError, select_model, validate_registry
from .orchestration import load_json

CREDENTIAL_ENV = "OPENROUTER_API_KEY"
KEY_URL = "https://openrouter.ai/api/v1/key"
CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_REQUEST_BYTES = 256 * 1024
_ENDPOINT = re.compile(r"[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)+\Z")
_TERMINAL = re.compile(r"moderation|content[_ -]?(?:filter|policy)|guardrail|"
                       r"budget|credit|quota|permission|authoriz|authentic|refus|"
                       r"payment|safety|token[_ -]?limit", re.I)


@dataclass(frozen=True)
class Response:
    """Trusted injected transport result; body is bounded, untrusted bytes."""

    status: int
    headers: dict
    body: bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_request(method, url, headers, body, timeout):
    """Fixed-origin HTTPS, normal certificate checks, no credential redirects."""
    if (method, url) not in {("GET", KEY_URL), ("POST", CHAT_URL)}:
        raise ValueError("Unsupported gateway endpoint")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return Response(response.code, dict(response.headers),
                        response.read(MAX_RESPONSE_BYTES + 1))


def _transport_worker(pipe, method, url, headers, body, timeout):
    # Spawn passes arguments over its private pipe, never command-line secrets.
    # This is a cancellation boundary, not a security sandbox.
    try:
        pipe.send((True, _http_request(method, url, headers, body, timeout)))
    except Exception:
        pipe.send((False, None))
    finally:
        pipe.close()


def _transport(method, url, headers, body, timeout):
    """Bound DNS, headers and response reads by a one-shot worker deadline."""
    if (method, url) not in {("GET", KEY_URL), ("POST", CHAT_URL)}:
        raise ValueError("Unsupported gateway endpoint")
    _number(timeout, 0.001, 30)
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    worker = context.Process(target=_transport_worker,
                             args=(sender, method, url, headers, body, timeout), daemon=True)
    started = False
    until = time.monotonic() + timeout
    try:
        worker.start()
        started = True
        sender.close()
        remaining = max(0, until - time.monotonic())
        if not receiver.poll(remaining):
            raise TimeoutError("Gateway request deadline expired")
        succeeded, response = receiver.recv()
        if not succeeded:
            raise OSError("Gateway transport failed")
        return response
    finally:
        receiver.close()
        sender.close()
        if started:
            worker.join(timeout=0.05)
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=0.1)
            if worker.is_alive():
                worker.kill()
                worker.join(timeout=0.1)
            if not worker.is_alive():
                worker.close()


def _key(environ):
    value = environ.get(CREDENTIAL_ENV)
    return value if (isinstance(value, str) and 8 <= len(value) <= 4096
                     and all(33 <= ord(char) <= 126 for char in value)) else None


def _number(value, low, high):
    if (type(value) not in {int, float} or not math.isfinite(value)
            or not low <= value <= high):
        raise ValueError("Invalid bounded number")
    return value


def _result(status, reason, calls=0, **extra):
    return {"schema_version": 1, "provider": "openrouter", "status": status,
            "reason": reason, "provider_calls": calls, "quota_reserved": False,
            **extra}


def _json_response(response):
    if (not isinstance(response, Response) or type(response.status) is not int
            or not isinstance(response.headers, dict)
            or not isinstance(response.body, bytes)
            or len(response.body) > MAX_RESPONSE_BYTES):
        raise ValueError("Malformed gateway response")
    data = load_json(response.body)
    if not isinstance(data, dict):
        raise ValueError("Malformed gateway object")
    return data


def connection_status(*, environ=None):
    """Credential presence only; no account identifiers and no HTTP call."""
    present = _key(os.environ if environ is None else environ) is not None
    return _result("configured" if present else "blocked",
                   "credential_present_unverified" if present else "credential_unavailable",
                   credential_available=present, authenticated_metadata=False,
                   inference_verified=False)


def verify_connection(*, environ=None, transport=None, timeout=10):
    """Read authenticated key metadata, discarding all account and usage values."""
    environ = os.environ if environ is None else environ
    key = _key(environ)
    if key is None:
        return connection_status(environ=environ)
    try:
        _number(timeout, 0.1, 30)
    except ValueError:
        return _result("blocked", "invalid_timeout")
    try:
        response = (transport or _transport)(
            "GET", KEY_URL, {"Authorization": "Bearer " + key,
                             "Accept": "application/json"}, None, timeout)
        if 300 <= response.status < 400:
            return _result("blocked", "redirect_refused", 1)
        if response.status != 200:
            return _result("blocked", "authentication_denied" if response.status in {401, 403}
                           else "metadata_unavailable", 1)
        data = _json_response(response)
        metadata = data.get("data")
        if ("error" in data or not isinstance(metadata, dict) or "error" in metadata
                or type(metadata.get("is_free_tier")) is not bool):
            return _result("blocked", "invalid_metadata_response", 1)
    except Exception:
        # Never serialize exception messages, raw provider responses or credentials.
        return _result("blocked", "metadata_request_failed", 1)
    return _result("verified", "authenticated_metadata_only", 1,
                   credential_available=True, authenticated_metadata=True,
                   inference_verified=False)


def _policy(policy, request):
    fields = {"schema_version", "project", "candidates", "max_attempts",
              "request_timeout_seconds", "deadline_seconds"}
    if (not isinstance(policy, dict) or set(policy) != fields
            or type(policy["schema_version"]) is not int or policy["schema_version"] != 1
            or policy["project"] != request["project"]):
        raise ValueError("Project-specific policy required")
    candidates = policy["candidates"]
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= 3:
        raise ValueError("Bounded candidate list required")
    seen = set()
    for item in candidates:
        if (not isinstance(item, dict) or set(item) != {"registry_id", "provider"}
                or not isinstance(item["registry_id"], str)
                or not isinstance(item["provider"], str)
                or len(item["provider"]) > 120
                or not _ENDPOINT.fullmatch(item["provider"])
                or item["registry_id"] in seen):
            raise ValueError("Exact approved provider mapping required")
        seen.add(item["registry_id"])
    if type(policy["max_attempts"]) is not int or not 1 <= policy["max_attempts"] <= 3:
        raise ValueError("Invalid attempt limit")
    _number(policy["request_timeout_seconds"], 0.1, 30)
    _number(policy["deadline_seconds"], 0.1, 60)


def _messages(messages, request, key):
    if not isinstance(messages, list) or not 1 <= len(messages) <= 32:
        raise ValueError("Bounded text messages required")
    for message in messages:
        if (not isinstance(message, dict) or set(message) != {"role", "content"}
                or message["role"] not in {"system", "user", "assistant"}
                or not isinstance(message["content"], str)
                or key in message["content"]):
            raise ValueError("Plain public text only")
    encoded = json.dumps(messages, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if not 1 <= len(encoded) <= MAX_REQUEST_BYTES:
        raise ValueError("Messages exceed request bound")
    # A conservative byte/framing allowance, not a provider tokenizer claim.
    # The trusted host still owns exact tokenizer, quota and budget admission.
    if (type(request["input_tokens"]) is not int
            or request["input_tokens"] < len(encoded) + 128 * len(messages)
            or type(request["output_tokens"]) is not int
            or not 1 <= request["output_tokens"] <= 4096):
        raise ValueError("Insufficient prompt allowance or excessive output bound")
    return hashlib.sha256(encoded).hexdigest()


def _retry_delay(headers, attempt, now):
    delay = min(0.5 * 2 ** (attempt - 1), 2)
    value = next((value for name, value in headers.items()
                  if isinstance(name, str) and name.lower() == "retry-after"), None)
    if value is None:
        return delay
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError("Invalid retry interval")
    if re.fullmatch(r"[0-9]+", value):
        return max(delay, int(value))
    parsed = email.utils.parsedate_to_datetime(value)
    if parsed.tzinfo is None:
        raise ValueError("Invalid retry date")
    return max(delay, parsed.timestamp() - now)


def _price_ceiling(value):
    """JSON numeric ceiling cannot round above the approved decimal price."""
    approved = decimal.Decimal(str(value))
    number = float(approved)
    return math.nextafter(number, 0) if decimal.Decimal(str(number)) > approved else number


def _retryable_error(data, status):
    """Accept only unambiguous transient envelopes, including typed metadata.

    Unknown/raw provider metadata is terminal. The supported typed vocabulary is
    intentionally narrow: rate_limit_exceeded/429 and provider_overloaded/503.
    Other provider types need a separately reviewed extension, never text guessing.
    """
    error = data.get("error")
    if (set(data) != {"error"} or not isinstance(error, dict)
            or not set(error) <= {"code", "message", "metadata"}
            or type(error.get("code")) is not int or error["code"] != status
            or status not in {429, 503}):
        return False
    if "message" in error and not isinstance(error["message"], str):
        return False
    if _TERMINAL.search(json.dumps(error, ensure_ascii=False)):
        return False
    if "metadata" not in error:
        return True
    metadata = error["metadata"]
    expected = "rate_limit_exceeded" if status == 429 else "provider_overloaded"
    if (not isinstance(metadata, dict) or "error_type" not in metadata
            or not set(metadata) <= {"error_type", "provider_code"}
            or metadata["error_type"] != expected):
        return False
    if "provider_code" not in metadata:
        return True
    code = metadata["provider_code"]
    if type(code) is int:
        return code == status
    if isinstance(code, str):
        # rate_limited is the exact upstream alias in the documented 429 example.
        return code == str(status) or (status == 429 and code == "rate_limited")
    return False


def _content(data, model_id):
    """Reject partial/error/refusal/tool results without routing around them."""
    if "error" in data:
        return None, "provider_error"
    choices = data.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        return None, "malformed_completion"
    choice = choices[0]
    message = choice.get("message")
    if "error" in choice or not isinstance(message, dict):
        return None, "partial_or_failed_completion"
    if "error" in message or not isinstance(choice.get("finish_reason"), str):
        return None, "partial_or_failed_completion"
    if message.get("refusal") or choice.get("finish_reason") in {"content_filter", "error"}:
        return None, "content_refused"
    if (message.get("tool_calls") or message.get("function_call")
            or choice.get("finish_reason") == "tool_calls"):
        return None, "unexpected_tool_result"
    if choice.get("finish_reason") != "stop":
        return None, "partial_or_failed_completion"
    if data.get("model") != model_id:
        return None, "model_identity_mismatch"
    content = message.get("content")
    if message.get("role") != "assistant" or not isinstance(content, str) or not content:
        return None, "malformed_completion"
    return content, None


def complete(registry, request, evidence_loader, messages, policy, *, admit=None,
             environ=None, transport=None, clock=time.time,
             monotonic=time.monotonic, sleep=time.sleep):
    """Explicit text generation with independently gated sequential failover.

    ``evidence_loader()`` returns fresh evaluator evidence before each attempt.
    ``admit(metadata) is True`` means the trusted caller has atomically admitted
    this exact attempt against its real quota/cost ledger. Neither callback is
    implemented by this adapter. Metadata includes the prompt SHA-256, not text.
    Keep reservations on unknown outcomes; reconciliation belongs to that host.
    Evidence/admission callbacks run synchronously and must enforce their own
    deadlines. The one-shot worker bounds network time, not callback execution.

    Provider mappings must use the full endpoint slug reviewed by the caller,
    including variant/region when present. Bare provider families are refused;
    actual endpoint inventory validation remains part of host admission.

    Only definite, content-free HTTP 429/503 errors permit another attempt. POST
    transport failures, refusals, partial results and HTTP-200 errors never do.
    Returned content is for the caller; it must not be stored as a public receipt.
    """
    environ = os.environ if environ is None else environ
    key = _key(environ)
    if key is None:
        return _result("blocked", "credential_unavailable")
    if not callable(admit) or not callable(evidence_loader):
        return _result("blocked", "trusted_host_admission_required")
    try:
        registry, request, messages, policy = copy.deepcopy((registry, request, messages, policy))
        validate_registry(registry)
        if type(registry["schema_version"]) is not int:
            raise ValueError("Integer registry schema required")
        _policy(policy, request)
        if request.get("privacy") != "public":
            return _result("blocked", "public_text_only")
        prompt_digest = _messages(messages, request, key)
    except (ValueError, TypeError, KeyError, OverflowError):
        return _result("blocked", "invalid_configuration")
    deadline = monotonic() + policy["deadline_seconds"]
    attempts = []
    calls = 0
    for attempt in range(1, policy["max_attempts"] + 1):
        candidate = policy["candidates"][min(attempt - 1, len(policy["candidates"]) - 1)]
        candidate_id = candidate["registry_id"]
        try:
            rows = [row for row in registry["models"] if row["id"] == candidate_id]
            if (len(rows) != 1 or rows[0]["provider"] != "gateway"
                    or rows[0].get("credential_env") != CREDENTIAL_ENV):
                return _result("blocked", "unapproved_gateway_candidate", calls, attempts=attempts)
            evidence = evidence_loader()
            if not isinstance(evidence, dict) or type(evidence.get("schema_version")) is not int:
                raise ValueError("Integer evidence schema required")
            decision = select_model(dict(registry, models=rows), request,
                                    evidence, environ=environ, now=clock())
            selected = decision["selected"]
            if selected is None:
                return _result("blocked", "model_ineligible", calls, attempts=attempts,
                               rejected=decision["rejected"])
            admission = {"project": request["project"], "attempt": attempt,
                         "selection": dict(selected), "provider": candidate["provider"],
                         "prompt_sha256": prompt_digest,
                         "input_tokens": request["input_tokens"],
                         "output_tokens": request["output_tokens"],
                         "max_cost_usd": request["max_cost_usd"]}
            if monotonic() >= deadline:
                return _result("blocked", "deadline_exceeded", calls, attempts=attempts)
            if admit(admission) is not True:
                return _result("blocked", "host_admission_denied", calls, attempts=attempts)
        except Exception:
            return _result("blocked", "evidence_or_admission_failed", calls, attempts=attempts)
        remaining = deadline - monotonic()
        if remaining <= 0:
            return _result("blocked", "deadline_exceeded", calls, attempts=attempts)
        payload = {"model": selected["model_id"], "messages": messages,
                   "max_tokens": request["output_tokens"], "stream": False,
                   "provider": {"only": [candidate["provider"]],
                                "order": [candidate["provider"]],
                                "allow_fallbacks": False, "require_parameters": True,
                                "data_collection": "deny", "zdr": True,
                                "max_price": {
                                    "prompt": _price_ceiling(rows[0]["pricing"]["input_per_million_usd"]),
                                    "completion": _price_ceiling(rows[0]["pricing"]["output_per_million_usd"]),
                                    "request": 0, "image": 0}}}
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(body) > MAX_REQUEST_BYTES:
            return _result("blocked", "request_too_large", calls, attempts=attempts)
        calls += 1
        attempts.append({"candidate": candidate_id, "attempt": attempt})
        try:
            response = (transport or _transport)(
                "POST", CHAT_URL, {"Authorization": "Bearer " + key,
                                   "Content-Type": "application/json",
                                   "Accept": "application/json"}, body,
                min(remaining, policy["request_timeout_seconds"]))
        except Exception:
            return _result("outcome_unknown", "post_transport_failed_no_replay", calls, attempts=attempts)
        if not isinstance(response, Response) or type(response.status) is not int:
            return _result("outcome_unknown", "malformed_transport_response", calls, attempts=attempts)
        if 300 <= response.status < 400:
            return _result("blocked", "redirect_refused", calls, attempts=attempts)
        if response.status not in {200, 429, 503}:
            return _result("blocked", "terminal_http_error", calls, attempts=attempts,
                           http_status=response.status)
        try:
            data = _json_response(response)
        except Exception:
            return _result("outcome_unknown", "malformed_response_no_replay", calls, attempts=attempts)
        if response.status == 200:
            content, failure = _content(data, selected["model_id"])
            if failure:
                return _result("blocked", failure, calls, attempts=attempts)
            if key in content:
                return _result("blocked", "credential_echo_refused", calls, attempts=attempts)
            return _result("completed", "text_received", calls, attempts=attempts,
                           model=selected["model_id"], content=content,
                           deadline_exceeded=monotonic() > deadline)
        # An HTTP status alone is insufficient proof of an unprocessed request.
        if not _retryable_error(data, response.status):
            return _result("blocked", "nonretryable_provider_error", calls, attempts=attempts)
        if attempt == policy["max_attempts"]:
            return _result("unavailable", "attempt_limit_reached", calls, attempts=attempts)
        try:
            delay = _retry_delay(response.headers, attempt, clock())
        except (ValueError, TypeError, OverflowError):
            return _result("blocked", "invalid_retry_after", calls, attempts=attempts)
        if monotonic() + delay >= deadline:
            return _result("unavailable", "retry_exceeds_deadline", calls, attempts=attempts)
        sleep(delay)
    raise AssertionError("bounded attempt loop must return")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Offline credential presence only")
    verify = commands.add_parser("verify", help="Read key metadata; no inference or spending")
    verify.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args(argv)
    result = connection_status() if args.command == "status" else verify_connection(timeout=args.timeout)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result["status"] in {"configured", "verified"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
