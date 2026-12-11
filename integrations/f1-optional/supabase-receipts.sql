-- REVIEW DRAFT ONLY. Do not apply to an existing application database.
-- Provision through the official migration workflow on a dedicated F1 test project.
begin;

create table public.f1_handoff_receipts (
    owner_id uuid not null default auth.uid() references auth.users(id),
    workspace_id uuid not null,
    receipt_id text not null check (receipt_id ~ '^[0-9a-f]{64}$'),
    revision text not null check (revision ~ '^[0-9a-f]{40}$'),
    engine text not null check (engine in ('codex', 'claude-code')),
    outcome text not null check (outcome in ('passed', 'failed', 'blocked')),
    evidence_sha256 text not null check (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz not null default now(),
    primary key (owner_id, workspace_id, receipt_id)
);
create index f1_handoff_receipts_scope_idx
    on public.f1_handoff_receipts (owner_id, workspace_id, revision, created_at desc, receipt_id);
alter table public.f1_handoff_receipts enable row level security;
revoke all on public.f1_handoff_receipts from public, anon, authenticated;
grant select on public.f1_handoff_receipts to authenticated;
grant insert (workspace_id, receipt_id, revision, engine, outcome, evidence_sha256)
    on public.f1_handoff_receipts to authenticated;
-- AND this signed boolean with any current or future permissive owner policy.
-- Missing, null, string, and true claims are denied.
create policy f1_receipt_permanent_session on public.f1_handoff_receipts
    as restrictive for all to authenticated
    using ((select auth.jwt())->'is_anonymous' = 'false'::jsonb)
    with check ((select auth.jwt())->'is_anonymous' = 'false'::jsonb);
create policy f1_receipt_owner_read on public.f1_handoff_receipts
    for select to authenticated
    using ((select auth.uid()) = owner_id);
create policy f1_receipt_owner_insert on public.f1_handoff_receipts
    for insert to authenticated
    with check ((select auth.uid()) = owner_id);
commit;
-- No UPDATE/DELETE policies; no service-role access from agent clients.
-- Check actual API grants, RLS, both identities and idempotent insert before use.
