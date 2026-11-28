# Component ownership handoff

The owner assigned exclusive Context7 engineering and execution to Claude Code.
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
with locked-component markers in shared config or implementation, outside the
same-repository `claude/` namespace. Review shared changes for obligations
that do not contain a recognizable marker. Branch naming is a coordination
boundary. Enforced review, protected branches and a required check are
repository settings. The check takes effect after its workflow and checker are
present on the default branch and in each receiving base. It reads Git objects and never runs PR code.

The lock applies to development, execution, integration, testing, evidence
regeneration, dependency and policy work. Unlock requires the six recorded
conditions. After verification, Codex may consume and verify native compatibility
with the delivered capability. Claude Code retains development ownership.
