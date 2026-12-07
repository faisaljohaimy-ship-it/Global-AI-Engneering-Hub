---
name: qwen-gguf-token-budget-review
description: Enforce an explicit raw token budget for one authorized UTF-8 text file against the pinned local Qwen2.5-0.5B GGUF vocabulary.
---

Choose one authorized relative `.txt` path under the input workspace and a positive token cap. Use the reviewed llama.cpp `b13000` Linux x64 archive and Qwen Q4_K_M model artifact described in the tool README.

```sh
python3 -I -B tools/qwen-gguf-token-budget/count.py \
  --workspace "$AUTHORIZED_INPUT_DIR" \
  --runtime "$REVIEWED_LLAMA_ARCHIVE" --model "$REVIEWED_QWEN_GGUF" \
  --max-tokens 128 prompt.txt
```

Use a read-only input mount with network disabled and a private temporary directory. Report the raw count, cap and pinned vocabulary. This receipt covers tokenization only. Chat framing, generation, actual context use and billing require separate evidence.
