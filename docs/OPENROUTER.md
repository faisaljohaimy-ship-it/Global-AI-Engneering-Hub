# OpenRouter: existing binding, explicit execution and bounded fallback

The gateway adapter adds a real call path without changing the offline model
selector. The initial host has no `OPENROUTER_API_KEY` binding: source and tests
exist, but live authentication, model generation and project readiness are not
asserted. Reuse an existing credential where it is already stored.

## Verify the available binding

```sh
python3 hub.py openrouter status
python3 hub.py openrouter verify --timeout 10
```

`status` is entirely offline. `verify` makes one authenticated
`GET https://openrouter.ai/api/v1/key` only when the environment already supplies
`OPENROUTER_API_KEY`. It does not generate content. Both commands omit credential
values, account labels, identifiers, balances and raw provider errors. Exit 0
means configured for `status`, or authenticated metadata for `verify`; exit 2
means blocked. The status command does not prove that the credential works.

Keep a credential in the host's approved secret store/environment. Do not paste it
into a command, public repository, workflow export or chat. An existing n8n
credential can remain inside n8n: use the [metadata verification workflow](N8N_OPENROUTER.md).
Signing into a browser does not by itself provision the project's API binding.

## Explicit inference interface

The public Python interface is `engineering_os.openrouter.complete`. No inference
CLI is exposed because selecting a model alone does not reserve quota or authorize
spending. The caller must supply:

| Input | Required contract |
| --- | --- |
| `registry` | Existing model-router schema; exact reviewed gateway model IDs/revisions and prices |
| `request` | Exact project/task, public data, token bound, quality/latency limits, permissions and cost ceiling |
| `evidence_loader()` | Fresh trusted evaluator evidence for the project and selected model on each attempt |
| `messages` | Bounded plain public text; no tools, multimodal input or arbitrary extra parameters |
| `policy` | Same project, at most three ordered candidates, each with one reviewed endpoint; bounded attempts and time |
| `admit(metadata)` | Trusted host's atomic per-attempt quota/cost admission; explicit boolean approval |

Policy structure (the identifiers below are illustrative, not working providers):

```json
{
  "schema_version": 1,
  "project": "example-project",
  "candidates": [
    {"registry_id": "approved-primary", "provider": "provider/region"},
    {"registry_id": "approved-alternate", "provider": "alternate/region"}
  ],
  "max_attempts": 2,
  "request_timeout_seconds": 10,
  "deadline_seconds": 20
}
```

The existing selector independently rechecks each candidate's project evidence,
reviewed revision, pricing, privacy, quota and quality. Discovery placeholders stay
blocked. The host admission callback is required; supplying a constant approval is
not an accounting implementation. The callback must validate the actual endpoint
inventory and reserve against a durable real budget. It receives a prompt digest,
selection and token limits, not the raw prompt. It must keep uncertain reservations
until the actual provider outcome is reconciled. Evidence/admission callbacks are
trusted host code and must enforce their own bounded execution.

The adapter uses a conservative input byte/framing allowance; it is not a provider
tokenizer. The host owns accurate accounting. Maximum output is 4096 tokens and
serialized request size is bounded to 256 KiB. The initial adapter admits public
plain-text tasks only. It returns content to its caller without logging it; the
caller must not publish private output as a receipt.

## Recovery policy

Each attempt sends one exact model, one allowlisted endpoint, no server model
fallback array, `allow_fallbacks: false`, `require_parameters: true`,
`data_collection: deny`, `zdr: true`, and approved price ceilings. The current
adapter requires an endpoint slug with a suffix/region and refuses broad provider
families; obtain the exact endpoint from current official provider metadata.

OpenRouter's server model fallback can include moderation refusals. The adapter
therefore classifies failures locally before using an approved alternate. The
initial conservative policy retries only definite content-free HTTP 429/503
errors, within the attempt/deadline budget and respecting `Retry-After`.
Authentication, permissions, moderation, budget, inconsistent error metadata,
malformed responses, partial content and unexpected tool output stop the route.
Unknown or denied candidates cannot inherit the primary's approval.

A POST timeout can mean the provider completed or billed the request. The result
is `outcome_unknown`; there is no automatic replay. Redirects are refused. The
default HTTPS transport is a one-shot process with a private pipe and a wall-time
cancellation boundary, including DNS/read stalls. That boundary is not a security
sandbox. A custom injected transport must respect the passed deadline and return
the bounded `Response` contract. Normal certificate verification remains enabled.

Provider privacy flags request upstream filtering. Current OpenRouter documentation
notes that some safety-retention endpoints may still qualify depending on account
settings; `zdr: true` alone is not an absolute no-retention guarantee. Verify actual
account and endpoint settings before extending beyond public data.

## Verify and activate

```sh
python3 -m unittest tests.test_openrouter tests.test_model_router tests.test_toolchain tests.test_openrouter_workflow
```

Tests use synthetic credentials, evaluator data, responses and isolated worker
cancellation; they do not establish live provider success. Complete real activation
in order: available authorized credential → authenticated metadata → reviewed
model/endpoint and fresh budget/quality evidence → atomic host admission → minimal
authorized inference → project integration receipt. Native Codex and Claude Code
loading remain separate checks. No host settings or model subscriptions are changed.

## Official contract references

- [Key metadata and limits](https://openrouter.ai/docs/api_reference/limits)
- [Provider selection and endpoint controls](https://openrouter.ai/docs/guides/routing/provider-selection)
- [Server model fallback semantics](https://openrouter.ai/docs/guides/routing/model-fallbacks)
- [Errors, structured types and retry hints](https://openrouter.ai/docs/api_reference/errors-and-debugging)
- [Aider OpenRouter conventions](https://aider.chat/docs/llms/openrouter.html)
- [OpenCode provider conventions](https://opencode.ai/docs/providers/)
