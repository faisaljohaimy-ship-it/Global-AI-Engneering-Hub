# V12 temporary Context7 responsibility proposal

**Decision pending.** This proposal requests a bounded temporary assignment. The current policy remains `LOCKED`, with Claude Code responsible for Context7 and Codex limited to reading status. Activation requires a separate owner-approved change to policy and permissions. [Current component ownership policy](../../../governance/policies/component-ownership.json)

## State at review

The trusted reference is `main` at `a7383579533c12e667abef38721c7606bb8be902` with Git tree `a93679ba60c2ddc898edfe408024e99cf1449c68`. PR #32 at `d6fdfc00c24fa05024c3b89725110df80d1bfa3c` remains a draft with merge conflicts. Its reviewed work and evidence are retained. The current main push has failures in the Verify test and Operating System unit jobs. Treat this as a baseline to reconcile before integration. [PR #32](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/32) · [Checks on the trusted reference](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/a7383579533c12e667abef38721c7606bb8be902/checks)

The checker reads the receiving base policy and rejects unsupported task states. The existing same-repository branch prefix identifies a workflow lane. Operator authentication and Codex grants require separate controls. The workflow validates base and head SHAs, reads the head as Git objects and executes the checker from the base. An ordinary PR can change its workflow definition, so verify the workflow source separately from the job result. [Trusted checker](../../../scripts/check_component_ownership.py) · [Ownership workflow](../../../.github/workflows/component-ownership.yml)

GitHub currently reports `main` as unprotected and returns no repository rulesets. CODEOWNERS covers the workflow, policy and checker, but the checker also executes SDK code that lacks a specific listing. Before automated attestation, the owner must establish protection on each receiving branch for those files, CODEOWNERS and executable dependencies such as `sdk/engineering_sdk.py`. Required exact-head review must cover those dependencies. The owner must verify a trusted-source check or retain an authenticated independent manual gate. [GitHub branch protection and status check sources](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

## Proposed temporary assignment

The repository owner may explicitly assign Codex responsibility for a named, time-limited recovery work item. Keep the overall component locked for integration and activation. The owner must bind the approved assignment to the authenticated designee, repository, exact receiving base, independent reviewer and named isolated lane. Enumerate the permitted paths, operations, fixture tests, allowed evidence locations and UTC expiry. Rights outside that record remain governed by the current lock.

| Authority | Proposed scope |
|---|---|
| Inspect | Read the exact approved source and preserve the incoming Claude Code history and evidence. |
| Implement | Repair only the defects and paths stated in the approved work item. Preserve unrelated changes and use an independent worktree. |
| Verify | Run named offline tests using synthetic or approved public fixtures, with no service credentials, network access or provider charges. |
| Record | Record exact input and output SHAs, authorized paths, tool/test results and data-boundary evidence. Keep evidence from separate actors attributable. |
| Integrate or activate | Remains reserved for the approved integration and release path. Merge, activation, publishing, provider use and security exceptions each require the applicable owner approval. |

The decision should name a receiving coordinator and the point at which protected files may change. The owner or currently authorized coordinator first submits a trusted-base policy and checker change for independent review under the existing policy. The temporary implementation lane receives rights only after the approved governance change is in force on the receiving base. An unauthenticated record, missing approval, different base, diff outside the allowed scope, expired window or revoked assignment must leave the current denial in force. Preserve the current locked behavior while staging the governance change. Test acceptance and refusal with synthetic governance fixtures before invoking the real component.

An authenticated owner decision must specify the handoff point and replacement reviewer if a conflict of interest arises. On revocation, expiry or completion, stop protected work, return responsibility to the recorded owner and preserve branch history and receipts. The owner controls the approval record, expiry and revocation. Renewed work requires a new recorded decision. The existing F2/F4 approvals, network boundary and private-data rules also govern the temporary assignment. [Owner decisions and existing conditions](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/31#issuecomment-7240696056)

## Six existing completion gates

The gates below still govern verified completion and consumption of the delivered capability. Keep them even if the owner approves a temporary assignment.

1. Claude Code declares implementation complete.
2. All conflicts are resolved.
3. Required tests pass on the exact revision.
4. Independent security review and required approvals are recorded.
5. The changes are merged through the approved integration path.
6. Commit SHA and success evidence are recorded.

The assignment owner must identify how the Claude Code declaration will be obtained. A Codex handoff can supply candidate evidence. Gate 1 still requires the declaration from Claude Code. After all six gates, the existing policy permits Codex to consume the approved capability and verify native compatibility, while development ownership remains with Claude Code. [Six gates and post-completion authority](../../../governance/policies/component-ownership.json)

## Separate option if Claude Code cannot provide the declaration

The current Gate 1 requires Claude Code to declare implementation complete. If that declaration becomes unavailable, the owner may commission a separate policy amendment. The amendment would require an authenticated completion attestation from the formally responsible assignee and an independent verification of the exact commit, source tree and evidence by someone who did not produce the work. The owner must review and approve the amendment before this substitute can count. Gates 2–6 continue to apply, including the distinct independent security review and required approvals.

## Owner decision record

Record the disposition, authenticated approver, exact trusted base SHA, designee, work item, permitted changes and tests, UTC start and expiry, receiving coordinator, independent reviewer, revocation channel, and confirmation of unchanged release gates and data boundaries. Until recorded and enforced, keep the lock and the current allocation of duties.

Use the proposed review template to capture the decision for independent review. Empty fields carry no authority. Approval and enforcement must come from the trusted receiving base. [Owner review template](V12_TEMPORARY_COMPONENT_ASSIGNMENT_OWNER_REVIEW.template.json)
