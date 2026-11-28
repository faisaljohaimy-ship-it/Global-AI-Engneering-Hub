# Component ownership handoff

The owner's 2026-11-28 recovery instruction assigned Context7 engineering and
execution exclusively to Claude Code and authorized Codex to repair the
governance mechanism. The integration coordinator recorded the ownership split
in the [#31 handoff](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/31#issuecomment-7240000577).
The [ownership policy](../../../governance/policies/component-ownership.json)
makes the decision effective for Codex sessions that read repository instructions.
PR #32 remains Claude Code's workstream. Codex access is limited to reading status.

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
with locked-component markers in the shared paths and prefixes declared in the
policy, outside the same-repository `claude/` namespace. Independent review covers
obligations outside those lists and changes without a recognizable marker.
Branch naming is a coordination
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
regeneration, dependency and policy work. The restriction applies to Codex-run
jobs. Claude Code continues to own the dedicated checks and CI for #32.
Unlock requires the six recorded conditions and a reviewed transition of the
checker and policy. The current checker fails closed on an unsupported policy
state. After verification, Codex may consume and verify native compatibility
with the delivered capability. Claude Code retains development ownership.
