# Optional offline citation selection

Keep the deterministic lexical search as the default. An explicit local model opt-in can select one of two to four quotable results using the caller's bounded question. The ranker independently repeats the same lexical search over the same authorized inputs and checks its JSON before running a model. It passes only labeled source lines and the question to the model. It renders the original path, line, quote, and digests from the verified lexical result.

The first quotable lexical citation is the deterministic fallback for malformed or stale JSON, integrity or runtime failures, and invalid or unknown labels. With no quotable result it returns no citation. A single citation needs no model. Model selection is a relevance heuristic. Treat the selected citation as source material and verify what it supports.

The model lane requires Linux x86-64 with AVX2, FMA and BMI2, Python 3.11+, glibc and system Bubblewrap with user/network namespaces. The lock file records the upstream archive, the exact executable and libraries exposed, and the weight digest. Supply the separately acquired publisher files locally. Bundle preparation and ranking never download an asset. The CPU-only model runs with fixed arguments, a stripped environment, no host project mount, no command tools and an unshared network namespace.

## Prepare the local bundle

From the repository root, set the absolute paths of the publisher archive, a new bundle directory, and the pinned local GGUF.

    python3 -I -B tools/offline-snapshot-research/rank_local.py prepare-bundle \
      --archive "$LLAMA_ARCHIVE" --output "$LLAMA_BUNDLE"

## Select from authorized source lines

Use matching scope, terms, and candidate limits for both commands. The ranking question may use up to 512 UTF-8 bytes. Omit the model flag and paths for deterministic selection.

    printf '%s' 'read only' |
      python3 -I -B tools/offline-snapshot-research/search.py \
        --root "$PWD" --source ARCHITECTURE.md --limit 4 |
      python3 -I -B tools/offline-snapshot-research/rank_local.py select \
        --root "$PWD" --source ARCHITECTURE.md --candidate-limit 4 \
        --terms 'read only' \
        --question 'Which role independently reviews the result with read-only access?' \
        --use-local-model --bundle "$LLAMA_BUNDLE" --model "$QWEN_GGUF"

Inspect the returned mode and reason to see whether the model selected the returned citation.
