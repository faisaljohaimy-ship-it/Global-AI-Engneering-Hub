---
name: git-bundle-handoff-review
description: Check a local incremental Git bundle against an authorized SHA-1 receiver before handoff, and report any missing prerequisite history.
---

1. Confirm the authorized local workspace, version-2 bundle and complete, stable recipient repository. Ask for the receiver's Git directory when the path is ambiguous.
2. Follow the [reviewed runtime profile](../../tools/git-bundle-handoff/README.md) and run `python3 tools/git-bundle-handoff/check.py --runtime <reviewed-runtime> --workspace <authorized-workspace> --bundle <relative-bundle> --receiver <relative-git-directory>`.
3. Report the prerequisite count when available, the checked recipient snapshot, and whether the check passed, found missing or unreachable prerequisites, or could not run.

The profile checks prerequisites without importing objects or contacting remotes. Verify bundle origin and pack payload integrity separately before import.
