---
name: jsonl-request-lifecycle-review
description: Audit request lifecycle correlation in an authorized JSON Lines file. Use when each request must have one started event and one subsequent finished event.
---

1. Identify one complete, authorized JSON Lines capture containing only the requested lifecycle events. Each event needs a simple `request_id` and `event` equal to `started` or `finished`. Use synthetic IDs during testing.
2. Run `python3 tools/jq-request-lifecycle/check.py --binary <reviewed-jq> --workspace <authorized-dir> --entry <relative-jsonl>` using the [reviewed jq release](../../tools/jq-request-lifecycle/README.md).
3. Report event count, request count and invalid sequences. Other requests may be interleaved. A missing, repeated or reversed event fails this check. Check capture boundaries before diagnosing a missing event in the application.
4. Keep the capture local. Exit 0 means all sampled lifecycles are complete, exit 1 indicates sequence findings, and exit 2 reports an unavailable or invalid capture, including duplicate JSON object keys.
