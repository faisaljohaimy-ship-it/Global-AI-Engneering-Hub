# GAIE OS V10 recovery handover

## Integration

The latest observed integration head is `e5d8d35b95289584204d7fdafc391656649ed8b4`.
It adds the wave-2 registry to #31 `9cdf90b773576771cbca24c7061c905f492811be`.
`main` was `65c84fe784489f0b6dd77eaabbe11afd4bfaf13d`. The journal digest,
SQLite fixture and governor fixture repairs are in #31. The governor fixture
compares bindings with an interpreter-only baseline and still requires the
trusted interpreter bin binding. All seven #35 workflows passed. The peer
merge superseded the two in-flight broad checks at `9cdf90b` through the
repository's Actions concurrency policy.

1. Observe the current #31 Actions runs to completion. Match the head SHA
   and independently review the F5 and concurrent lane deltas before approval.
2. Use the ownership handoff in #33 `2e992d5` for the Context7 block. Claude
   Code owns the reconciliation, the guarded host path and the Scenario I
   evidence after combining the approved code. The free entitlement, credential
   binding and live safety check remain release gates for hosted activation.
3. Bring the approved native Codex delivery from #37 through #31. The clean-home CLI
   receipt and reciprocal synthetic checkpoint describe local host integration.
   A model-backed fresh session and exact integrated CI remain open.
   At #37 `268bbb5`, the component-ownership workflow uses
   `pull_request_target`, which the existing workflow safety test rejects.
   The protected workflow owner must reconcile the event and trusted-base
   bootstrap. The #37-based branch `codex/gaie-v10-pr37-recovery` carries the
   independently reviewed portable installer fix and nested coverage. The
   native SDK acceptance passed on that branch.
   #36 is a separate combined draft that predates the current ownership split.
4. Keep #25 separate under the decision in [MASTER_DOCS.md](MASTER_DOCS.md).
   Its parallel MASTER gate conflicts with the canonical manifest, and its
   earlier passing checks describe only its own head.
5. Follow [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) after approval. It
   requires a merge commit, seven main-push workflow results, a fresh dependency
   audit and owner publication on the exact merge commit.

## Linked projects

The existing Wow-bus #20 patch applied cleanly to `c608dcb`. The resulting
local candidate `4727a46` passed the locked install, build, type check, lint,
four runtime assertions and the Vercel v3 Build Output check. The candidate
also passed BILTIX checks and strict verification of the engineering hub pin.
The Vercel evidence shows three previews serving the same app under different
project identities. Verify each candidate's source and root before a deployment
or a production Git-link change. Existing healthy production deployments and
the separate BILTIX V2 project provide the known-good comparisons.

[V10 recovery evidence](../../evidence/gaie-20-layers/v10-recovery.json) gives
commit anchors, observed measurements, and the limits of the local evidence.
