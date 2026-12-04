---
name: openapi-compatibility-review
description: Compare two standalone OpenAPI documents locally and identify contract changes that would break existing consumers.
license: MIT
---

1. Confirm the baseline and proposed version, written as standalone JSON OpenAPI specifications, are authorized synthetic or redacted files inside the workspace. Establish the versioning policy before interpreting a change.
2. Confirm the local Linux x86_64 oasdiff binary matches the published archive and binary hashes in the evidence. In a read-only, no-network sandbox, run python3 tools/oasdiff-contract/check.py OASDIFF_BINARY WORKSPACE BASE_JSON REVISION_JSON.
3. Report the exit code and each consumer-facing breaking change. Exit 0 means oasdiff found no errors or warnings, exit 1 means it found one or more definite or potentially breaking changes, and exit 2 means the comparison could not run. External references are disabled. Review upstream detection coverage before using the result as a release gate.
4. When changing a contract, demonstrate the check passes on an additive edit and fails on removal of a required operation. Leave the input documents unchanged.
