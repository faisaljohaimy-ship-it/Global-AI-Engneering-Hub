# F1 operations kit integration

Owner scope, 2026-12-07: review F1 0.2.3, PR #95 and `deploy/f1-runtime`, prepare
an always-on operations ZIP, then merge and publish it. This extends the existing
operating-system specification without changing the runtime or the Hub version.
The runtime remains pinned to `c3055ab0234bc19c8510acffc8cf71811538ecfc`.

## Intended behavior

The kit contains installation planning and isolated staging, explicit host apply,
SQLite backup/verification/restore to a new destination, an offline status
dashboard, six systemd unit files, a resumable 48-hour sampler, hosting costs and
the execution prompt. Host apply requires a reviewed, root-owned pinned checkout.
Runtime state and evidence live outside Git with private permissions.

The sampler distinguishes a short local smoke run from host sampling. Finishing
48 hours of sampling is not host acceptance: worker/supervisor failure, reboot,
network-isolation and restoration drills still need recorded host evidence.
Two workers on one host do not establish high availability across hosts.

## Acceptance criteria

1. Keep the core runtime, `VERSION`, existing release tags and protected component
   ownership policy unchanged. The installer rejects source drift and unsafe
   destination ownership/modes. No hosting purchase or remote installation occurs.
2. Retain the reviewed tools, meaningful negative tests, recovery instructions,
   hosted-cost sources and Arabic execution prompt in a self-contained kit source
   directory. Keep live databases, payloads, private paths and host identifiers out
   of the public archive. Public validation is a scoped summary; retained raw local
   evidence is not rewritten to imply another execution environment.
3. Run pinned upstream runtime tests and kit tests, including backup integrity,
   restore refusal/permissions, sampler resume/time evidence and deterministic
   archive verification. Check shell syntax and unit files when available.
4. Add kit testing/build/upload steps to the existing `verify/test` job without
   relaxing its existing checks or creating a separate release gate. Each archive
   records its source commit and publication channel. Pull-request builds remain
   candidates. The source SHA in a main artifact must equal the successful push
   workflow's exact commit.
5. Obtain independent review of the final diff; verify GitHub commit signatures,
   all required current-head checks, CodeQL, Code Quality and the required Preview
   deployment. Merge through a pull request using a merge commit and the expected
   reviewed head SHA. No administrative bypass or protection changes.
6. Verify the resulting main-push workflow and uploaded artifact before reporting
   publication complete. Record its run URL, merge SHA and artifact identity.
   Retain the ZIP/checksum before the 30-day Actions retention expires. This kit
   publication is not an Engineering OS Release and creates no release tag.

## Evidence boundaries

Local Python checks, real local runtime smoke tests, static systemd validation
and HTML safety checks are distinct from live systemd, browser rendering,
external hosting and a real 48-hour trial. Unperformed checks remain unperformed.
No API/model workload or hosting spending is necessary for publishing this kit.
The original 0.2.3 test report and newer CI runs must keep separate identities.

## Recovery and rollback

For repository integration, revert the merge through a new reviewed PR; do not
rewrite branch history or reuse release tags. A downloaded archive and its
checksum remain the operator's rollback reference.

For an installed host, use the kit's stop/backup/verify/restore runbook. Restore
into a new private destination, inspect the recovered state and explicitly choose
the service state path before resuming. The installer refuses to overwrite an
existing installation, and publishing this source does not alter any host.
