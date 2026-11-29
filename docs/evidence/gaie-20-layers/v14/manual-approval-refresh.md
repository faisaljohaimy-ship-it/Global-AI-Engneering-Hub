# PR #43 manual approval and base refresh

This procedure awaits the owner's authenticated disposition. It applies to
recovery of main through PR #43. The release version has a separate approval
and provenance gate.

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
