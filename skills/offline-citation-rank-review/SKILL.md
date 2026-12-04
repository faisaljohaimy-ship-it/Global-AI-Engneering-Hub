---
name: offline-citation-rank-review
description: Select one exact citation from approved local lexical results, optionally using a pinned CPU-only Qwen model without networking.
license: MIT
---

Select the explicitly authorized source scope and run `offline-snapshot-research` first. Keep the source paths, terms, and candidate limit identical when you pipe its JSON into `tools/offline-snapshot-research/rank_local.py select`. Follow `tools/offline-snapshot-research/README-local-ranker.md` for the verified bundle and the exact command.

Use the deterministic result by default. Enable `--use-local-model` only for a caller-authorized ranking question over the selected sources. The pinned local model chooses a label and the adapter renders the original citation. Report the path, line and source digest, and identify whether the model selected it or the deterministic fallback supplied it.
