---
name: session-usage-report
description: Measure Claude Code session usage from the owner's own transcript files - model calls, uncached and cached input tokens, output tokens, cache hit rate, subagent and skill use, and the costliest turns. Use for an explicit session usage, token, cache or context-size review. Read-only, no model call, output kept private.
---

# Session usage report

Measured usage beats estimates. This skill runs Anthropic's session analyzer
(`scripts/analyze-sessions.mjs`, Apache-2.0, unchanged from
`anthropics/claude-plugins-official@5f07a0a7df167885abcea9e612a338d33dc6992f`) on
transcript files and reports the numbers.

1. Name the transcript directory. Always pass `--dir`: without it the analyzer reads
   every project under `~/.claude/projects`. Use only the owner's own transcripts for
   the sessions under review.
2. Write the result to a private directory outside Git, never to the checkout:
   ```sh
   mkdir -p -m 700 "${GAIE_HOME:-$HOME/.gaie}/session-usage"
   node <skill-dir>/scripts/analyze-sessions.mjs --dir <transcripts> --json --since 7d \
     > "${GAIE_HOME:-$HOME/.gaie}/session-usage/report.json"
   ```
   The JSON holds prompt text in `top_prompts` and `cache_breaks`. Do not commit it
   and do not quote prompt text in a report.
3. Report numbers only: `overall.api_calls`, the uncached, cache-write and cache-read
   input tokens, output tokens, the cache hit rate, `by_subagent_type` and
   `by_skill`. Compare them with the route's budget and name the largest contributors
   by project, skill or subagent type.
4. State the limits. The analyzer counts what the transcripts record (it deduplicates
   streamed entries by request id). It does not price the usage, and it does not
   prove what happened in sessions whose transcripts are absent.

Requires Node.js 18 or later and nothing else. The analyzer reads files only: no
network, no child process, no writes.
