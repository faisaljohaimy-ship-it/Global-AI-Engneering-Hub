# F1 shared cost profile — proposed host integration

Extend the existing twenty layers; do not add a twenty-first layer, a second
router, compressor, secret store or agent loop. This profile is an offline
selector and comparison helper, not a provider gateway or an authorization
mechanism. It executes no model, tool, installation, network request or cache write.

## One architecture, two native clients

The existing F1 Master Router and selected skill remain authoritative. Claude
Code uses its reviewed native setup, and Codex uses its generated skill
projection. Both call the same profile only for applicable engineering work;
ordinary prompts need no extra routing, tools or model calls. Keep the native
account, subscription, model selection and existing approval boundaries intact.
Use the provider's documented native prompt caching; a host-managed cache is
not evidence of a cache hit or a lower bill.

| Capability | Intended role | Admission rule |
|---|---|---|
| Serena | Read symbols and references instead of whole files | Reuse existing pinned, reviewed symbol path and current host evidence |
| Context Mode | Index selected authorized local material | Reuse existing lock; do not attach an unreviewed server or enable its execution surface by default |
| Headroom | Compress selected tool JSON and logs | Existing single SDK/worker, private verified originals and no-network boundary |
| RTK | Optional terminal experiment | Disabled by default; compare against original and Headroom independently; never stack compressors |
| Prompt caching | Reuse stable provider-supported prefixes | Native/approved provider controls only; never rewrite protected prefixes to chase hits |
| Valkey | Scoped artifact cache and deduplication | Existing reviewed capability is not a running cache; require per-project/account/revision namespace, TTL and access controls; no secret or response-cache sharing |
| LiteLLM | Explicit API-only model routing and spending limits | Separate approved adapter, provider/model allowlist, hard budget reservation and no automatic paid fallback; never proxy native subscription credentials |
| Langfuse | Private cost and quality metrics | Optional, local or explicitly authorized private sink; redact prompts, logs, credentials and identifiers; never enable external telemetry silently |
| Batch API | Deferred authorized API jobs only | Explicit provider support, approved budget, idempotency and no duplicate submission; never delay an interactive request |

## Use and verify

From a reviewed hub checkout, prepare a small JSON object on stdin; provide
only the host, input category, flags and verified capability names. No actual
prompt, credentials, environment values, account data or private repository
paths belong in the input. For example, a synthetic planning fixture:

```sh
printf '%s\n' '{"host":"codex","kind":"log","ready":["headroom"]}' | python3 -I -B skills/ultra-context-optimization/scripts/cost_profile.py plan
```

Use `claude-code` instead for Claude Code. A ready name is a caller-supplied
assertion that must be checked against the current host's independently reviewed
receipt; a returned plan is advice, not a grant or actual activation. If the
profile is unavailable, retain original content and existing native routing.
An unavailable optional tool must not stop the ordinary native session. For API
work, a blocked plan stays blocked; a candidate route must still pass the
existing authenticated cost/permission gate and atomic budget reservation.

Run `python3 -m unittest discover -s tests -p test_f1_cost_profile.py` before
promotion. Separately verify exact source pins, generated Codex projection,
Scenario I installation, and all twenty layers; do not edit old receipts to
simulate a successful run. Verify fresh bilingual sessions on each supported
host and rollback without touching sign-in or account settings. No live run is
required for this offline candidate; any future metered run needs approval.

## Cost and quality acceptance

Compare the same accepted workload, model, host, billing scope and quality suite.
Use real provider billing receipts, independently authenticated and reconciled
with the account, rather than character counts or synthetic fixture results.
The compare command accepts integer micro-USD charges for genuinely metered
work, checks equal identities and caller-attested quality/receipt status, and
reports the arithmetic difference. It cannot authenticate receipts itself.
For flat subscriptions, record the real quota/window counters and paid extras
separately; do not invent per-request dollars or infer savings from tokens.

Record input, cached input, output and reasoning tokens when available, cache
hits, elapsed time, actual billed cost, successful task completion and mandatory
quality/security outcomes. Reject regressions or higher billed cost; preserve
originals and the working path. Set any spending ceiling only with the owner's
explicit approval. Do not purchase, top up, deploy or claim guaranteed savings.

## Optional shared quality and receipt-mirror integrations

Both native hosts use the same F1 policy in `references/optional-integrations.md`.
Superpowers supplements a selected task with at most one verified, nonduplicative
skill; F1 remains the sole orchestration authority. Supabase is an opt-in,
metadata-only receipt mirror, not a replacement for the local MemoryStore,
lease journal or original artifacts. No remote activation is assumed. Apply the
independent host, account, isolation, security and budget acceptance gates in
that guide before relying on either optional integration.
