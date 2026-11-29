# PR #43 manual approval and base refresh

GitHub records the owner account merging PR #43 at 2026-11-29 13:16:38 UTC.
The merge is `8f67de2639113f2f7f56d9f6976aaf48590743f9`, with two parents and
the exact checked tree below. No independently submitted GitHub approval
appears in the PR review list. The review procedure below is the recorded
pre-merge handoff. The release version has a separate approval and
provenance gate.
[Merge commit](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/8f67de2639113f2f7f56d9f6976aaf48590743f9)

| Reference | SHA |
| --- | --- |
| Receiving branch main | `3a1998eb9d26189a62bfc709c8b9bd67774f9f95` |
| Updated PR head | `142f3788ad3ee6d1334d7f0a2df9167321da9396` |
| GitHub prospective merge checkout | `857f16450f3fe326b9942063ef21a6d97eddc10f` |
| Prospective merge tree | `f26159ac224ef77257e5d51b43230d4d08d96127` |

## Why the base changed

Three commits added four tool candidates, six motion concepts and a discovery
note to main. Both main Python jobs reported 32 failures including 27 caused by
the pinned motion catalog growing from 156 to 162 entries. The PR refresh
restores the previously verified 156-entry catalog byte for byte, keeps all
four tool entries, and preserves all six motion records in the separate
source-bound discovery evidence. The motion policy, trusted ownership chain,
and Claude handover retain their exact prior blobs.
[Base Verify](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46230384080) ·
[Base OS](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46230384077) ·
[Synced PR](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/43)

69 targeted motion and hub tests passed locally on the updated tree. The
ownership checker passed on the exact receiving base. The static security
scan passed for the changed index. A07 independently confirmed the relocation
preserves all records and revalidated the existing L01, L08, L14, L17 and L20
receipts against unchanged source closures. Their original hosted execution
remains at the previous head. The local SQLite refusal fixture passed. Local
LiveAudit had two host-dependent probe PermissionErrors (SEC-07 and SEC-16)
when using approved private temporary state outside Git, with no open high or
critical finding reported in that run. The hosted broad checks supply the
canonical receiving-host result.
[Fresh ownership](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46234286526) ·
[Fresh Verify](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46234286542) ·
[Fresh OS](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46234286522)

## Fresh hosted result

All 11 jobs passed across the eight required PR workflow classes on the
updated head and prospective tree. Both broad jobs checked out `857f164`
and each covered 2,596 Python cases with 113 skips, 15 expected failures and
zero unexpected failures. The 31 Headroom cases and the downstream Chromium
and Motion Studio runtime evidence also passed. Final audited GitHub reading
showed zero formal reviews on the current head. No different account with
repository write, maintain or admin permission appeared in the collaborator
listing. An eligible independent reviewer still needs to be identified.
[PR checks](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/43/checks)

## Main push verification

All seven required workflows passed on the exact merge at `8f67de2`.
Both broad Python jobs recorded 2,596 cases each, including 113 skips
and 15 expected failures, with zero unexpected failures. Verify also
ran the 31 locked Headroom cases. The fresh Chromium and Motion Studio
job uploaded artifact 15313240247.

| Workflow | Result |
| --- | --- |
| Dependency audit | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596073) |
| Governor isolation | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596163) |
| Motion cross-browser | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596121) |
| Next generation intelligence | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596144) |
| operating-system | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596217) |
| Security audit | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596176) |
| verify | [Success](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/actions/runs/46266596096) |

The published release observed after verification was engineering-os-v0.1.4.
The release gates still include the independent GitHub approval record and
the outstanding operational requirements in the V14 evidence. The current
tag and publication state apply only to the exact verified observation.
[Published releases](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/releases)

## Manual gate

1. Verify the current base, head, prospective tree and all newly triggered
   required GitHub workflow results. Use the exact SHAs in the table only
   while all the references still match.
2. The owner records authenticated disposition in PR #43 naming the base,
   head, prospective tree, and the separate eligible reviewer. The scope
   is recovery of main only after required checks and an independent approved review.
3. The named reviewer submits an `APPROVED` review through GitHub on the
   exact head. The reviewer account is distinct from the PR author and
   independent of the implementation.
4. Recheck reviews and refs immediately before merging. Use the documented
   two-parent merge method pinned to the reviewed head. Record the actual main
   merge commit and verify its required push runs before moving main again.
5. Complete the independent release gates and provenance before publishing
   the nominated engineering release.

A change to the head, base or resulting tree invalidates this exact
authorization record and requires the affected checks and review again.
[Release checklist](../../../specs/gaie-20-layers/RELEASE_CHECKLIST.md)
