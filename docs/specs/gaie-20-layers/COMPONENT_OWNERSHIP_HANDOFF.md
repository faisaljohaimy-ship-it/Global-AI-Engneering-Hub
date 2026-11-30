# Component ownership handoff

The owner assigned exclusive Context7 engineering and execution to Claude Code.
The [ownership policy](../../../governance/policies/component-ownership.json)
makes the decision effective for Codex sessions that read repository instructions.
PR #32 remains Claude Code's workstream. Codex access is limited to reading status.

## V21 status on 2026-11-30

The trusted main checked was `58c543d1eca7833cdd74e16af3d787c410812808`.
[PR #32](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/32)
is an open draft with merge conflicts at
`d6fdfc00c24fa05024c3b89725110df80d1bfa3c`. That revision is absent from
main. [PR #31](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/31)
already merged, so the receiving coordinator must confirm a current
integration target before the authorized lane resolves conflicts.

| Completion condition | Observed state |
| --- | --- |
| Claude Code declares implementation complete | Recorded for `a58a1067f6047c697bc546f20d94abb5465fdfbd`, an ancestor of the current head. [Claude Code handoff](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/32#issuecomment-7240548097) |
| Conflicts resolved | Open. The authorized lane must reconcile the Scenario I receipt on the final receiving tree. |
| Required tests pass on the exact revision | Open. GitHub returned zero check runs on the observed PR head. [Exact-head checks](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/d6fdfc00c24fa05024c3b89725110df80d1bfa3c/checks) |
| Independent security review and approvals recorded | F2 and F4 owner decisions are recorded with conditions. Independent review of `3188715..a58a106` and the exact receiving revision is pending. [Owner decisions](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/32#issuecomment-7240615366) |
| Merge through the approved path | Open. PR #32 has no merge commit. |
| Commit SHA and success evidence recorded | Open. The final merged SHA and its success receipt are pending. |

Use the [temporary assignment proposal](V12_TEMPORARY_COMPONENT_ASSIGNMENT.md)
if recovery requires a different implementation actor. The authenticated owner
decision must identify the exact receiving base, actor, isolated lane, allowed
paths and operations, tests, evidence locations, expiry, and independent reviewer.
The authorized governance change must then take effect on the receiving base.
Until that point the current ownership policy applies.

## Preserved work

- Shared handoff reference `c1064dab364c0d6423cf75e49ab51e8cf254ddc8`.
- Historical guarded Codex source `c56ebc42324a8ffd23b2bd8a8bf69688fd5088e4`
  remains in PR #33 history. Exclude it from the independent Codex delivery.
- [Prior offline evidence and outstanding gates](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/c0c9c2f9bf8703c036019699753f5a2a450868fc/docs/specs/gaie-20-layers/CODEX_HANDOFF.md) remain
  available for Claude Code. They include the Scenario I conflict, F2/F4,
  argument guarding and the independent credential binding requirement.
- The private coordination checkpoint retains paths to the historical local
  worktrees and trial receipts. Public Git receives only safe references.

## Enforcement

The trusted-base check rejects locked paths, protected gate files and changes
with locked-component markers in shared config or implementation, outside the
same-repository `claude/` namespace. Review shared changes for obligations
that do not contain a recognizable marker. Branch naming is a coordination
boundary. Enforced review, protected branches and a required check are
repository settings. The ordinary pull request workflow checks out the event's
exact base before it runs the base checker and policy. It fetches the exact head
as Git objects. If either gate file is missing on the base, the workflow fails
and reports that no attestation was produced.

The initial installation requires independent manual owner review. A green
ordinary pull request job is a diff result. Authoritative enforcement also
requires protection for the workflow definition, checker, policy and CODEOWNERS
on each receiving branch, with approval required from the owner for changes to
those files. Verify that check requirements are bound to a trusted workflow
source before treating the status as an attestation. Until that is verified, the
manual owner review remains required for release.

The lock applies to development, execution, integration, testing, evidence
regeneration, dependency and policy work. Unlock requires the six recorded
conditions. After verification, Codex may consume and verify native compatibility
with the delivered capability. Claude Code retains development ownership.
