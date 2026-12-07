---
name: jsonlines-ndjson-framing-review
description: Check physical NDJSON framing and the expected count of a small synthetic export offline.
license: MIT
---

1. Select one authorized synthetic NDJSON file directly in a workspace, with an independently known expected object count from 1 to 100.
2. Acquire the [reviewed jsonlines and attrs wheels](../../tools/jsonlines-ndjson-framing/README.md) and run the offline checker. Keep source records out of the report.
3. Report the count if framing is valid. For malformed framing, report the physical line and fixed reason. Compare counts only after every record has passed.
4. Use this check for export framing and completeness. Apply the separate request lifecycle or OpenAI Batch checks when the input has one of those domain-specific contracts.
