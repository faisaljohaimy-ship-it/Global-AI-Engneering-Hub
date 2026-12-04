---
name: offline-citation-index-review
description: Find exact citations repeatedly in an explicitly authorized local snapshot list using a private SQLite FTS5 cache.
---

# Offline citation index review

Use this skill to run repeated citation searches against the same authorized local snapshots. Request an absolute root, the exact source-relative paths, the query and an owner-only cache directory outside the repository. For a one-off search, use the existing lexical snapshot tool.

Use `tools/offline-snapshot-research/index_local.py` with the local SQLite FTS5 runtime. Run its `build` command only after the caller authorizes that cache write. For `query`, repeat the same explicit paths and pass the query on stdin. Keep sources read-only and the cache private. Never include credentials, undeclared paths, or external connections.

Report the search mode, any fallback reason, and the matching path, line, quote and source digest. The tool validates the current source identity and checks exact matches against the original file. If the cache is stale, use the scoped lexical result, and rebuild only when authorized. See `tools/offline-snapshot-research/README-local-index.md` for runtime requirements and examples.
