# F1 optional integrations: Superpowers and Supabase

This extends the cost-profile candidate without changing the twenty layers,
native account authentication, F1 Master Router, existing grants, local
MemoryStore or task journal. No duplicate orchestration, automatic provider
call, cloud resource purchase or installation is part of this change.

## Superpowers

Upstream: https://github.com/obra/superpowers (MIT).
Discovery pin v7.0.2, commit 22f0b463e7a5e579904dd6211a520321035526f7:
https://github.com/obra/superpowers/releases/tag/v7.0.2 .
This is a version to review, not an approval or installation receipt. Confirm
the exact installed source/version and license through the official host before
allowing the skills. Do not silently update or fetch an unpinned script.

- Claude Code: inspect existing plugin status. Only if absent and approved,
  use the official marketplace command documented upstream:
  /plugin install superpowers@claude-plugins-official.
- Codex: inspect the Plugins UI (CLI /plugins); only if absent and approved,
  select the official Superpowers plugin. Verify separately in both hosts.
- Disable optional telemetry through the official
  SUPERPOWERS_DISABLE_TELEMETRY setting, not by changing authentication.
- F1 retains control of route, task leases, independent review, scoped tools,
  approved agent count, budgets and release checks. Do not run a parallel
  Superpowers workflow or launch its additional agents by default. Review
  native session-start hooks and prove they do not conflict with F1. If they
  cannot be used selectively without a duplicate workflow, keep that plugin
  disabled for F1 rather than modifying protected hooks.
- In the existing F1 task, use quality_skill(engine, intent, verified_skills,
  already_covered=...) in scripts/optional_profile.py to select at most one
  reviewed skill for the current host. Read and execute it through the host's
  supported skill mechanism only within the existing F1 grant. No skill is
  selected for ordinary requests, missing evidence or work already covered.
  The selector itself neither loads nor runs the plugin.
- Acceptance: fresh Arabic/English sessions in each actual host, a failing
  test/debug task that invokes exactly the chosen skill, independent review,
  no duplicate stages, unchanged grants, ordinary-prompt abstention, and rollback.
  Installation alone is not successful invocation. No extra metered test calls.

## Supabase: optional shared verification receipts

The existing local MemoryStore, journal and originals stay authoritative.
Only share explicit approved work receipts between the two engines: opaque
workspace UUID, Git revision SHA, engine enum, outcome enum, evidence SHA-256
and deterministic receipt ID. No source, prompts, personal data, filenames,
logs, keys, embeddings or full memory dumps are permitted. A digest is not a
signed attestation; resolve and verify evidence locally. No automatic decision,
lease acquisition, release approval or write authority is derived from a mirror.

Choose an explicitly authorized dedicated F1 test project, within existing
free capacity. Do not reuse an application, visitor-auth, client-data or
unrelated project. Confirm the plan and quota first; no paid branch, new
subscription, auto top-up or upgrade. The project reference must be recorded
only in approved private host configuration, not public Git. Never copy
service_role, secret key, database password or refresh token to agent context.
If there is no isolated free target, keep the adapter disabled.

Review integrations/f1-optional/supabase-receipts.sql as a draft schema, NOT an
applied migration. On the dedicated disposable development database, use the
official Supabase CLI migration workflow; inspect existing schema and API
exposure first. The table has owner-based RLS, nonanonymous authenticated
access, no public/anon access, and no UPDATE/DELETE grants for the client.
Use two real separate user identities to verify owner isolation. For shared
receipts both hosts must use the same approved F1 identity through their own
supported auth sessions. Same-owner workspace filtering is a client scope
check, not separate database authorization: do not share an identity across
untrusted workspaces. Use separate accounts/projects or a reviewed
membership-based policy if multi-tenant access is needed.

Configure the approved project ref, publishable key and short-lived user JWT
in a private host environment as F1_SUPABASE_APPROVED_REF,
F1_SUPABASE_PUBLISHABLE_KEY and F1_SUPABASE_USER_JWT. Never print them.
The local JWT claim check is only a guard; the server must authenticate and
enforce RLS. The Python standard-library adapter uses a fixed HTTPS project
origin, no ambient HTTP proxy or redirect, a bounded timeout, no retries,
no background polling, and explicit allow_remote=True. It does not store
credentials or local data.

After local F1 verification, the authorized coordinator can explicitly call
mirror(record, project_ref, allow_remote=True); it writes one immutable
receipt with duplicate suppression and verifies exact readback.
lookup(workspace_id, revision, project_ref, limit=10, allow_remote=True)
returns at most 20 same-scope envelopes, validates their content hashes, and
rejects unexpected data. Use an approved local record to populate the exact
five input fields; never invent evidence. Preserve local work on any denial,
timeout or readback failure. A remote POST may have succeeded before readback
failed; repeat only the same explicit immutable operation after review.

Official documentation: https://supabase.com/docs/guides/ai-tools/mcp ,
https://supabase.com/docs/guides/database/postgres/row-level-security .
Do not install an all-project, write-enabled MCP. If MCP is independently
needed, use the official project-scoped read-only configuration in the
dedicated development project, with least necessary features; authorize and
verify each host through its official OAuth flow.

Before activation, prove the live schema and grants, two-account negative
read/write tests, same-owner cross-engine receipt readback, duplicate handling,
no unauthorized mutation, offline fallback and restoration; run security
advisors and quota checks. No production migration or remote activation has
been performed by this patch. Full semantic memory/vector search, Realtime
and queues are excluded pending separate measured need and privacy review.

## Offline verification

From the repository root:
python3 -m unittest discover -s tests -p test_f1_optional_integrations.py

The focused Python suite covers local selection, strict envelope validation,
wrong-project/disabled/privileged access rejection, idempotent readback,
bounded exact-scope lookup and failure without retry. Its transport is mocked;
this is not a live database/RLS or native plugin test. Maintain the existing
release gate, genuinely regenerate source-bound receipts where needed, and
require independent review, signed current-head CI and exact-host acceptance.
