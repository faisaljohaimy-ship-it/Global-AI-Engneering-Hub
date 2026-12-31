---
name: prompt-token-budget-review
description: Measure the raw text token budget of one authorized UTF-8 prompt using OpenAI o200k_base offline. Use for a prompt with an explicit content-token cap, including Arabic or mixed-language text.
---

1. Confirm the input file is inside the authorized checkout and contains synthetic or public UTF-8 text. Ask for a nonnegative content-token limit if none was supplied.
2. Use the reviewed, isolated CPython 3.12 environment with `tiktoken` 0.14.0 and the checksum-verified `o200k_base` ranks. Versions and SHA-256 values are in `docs/evidence/f1-codex-qualification.json`. Report a missing dependency without downloading during the audit.
3. Run from the reviewed Hub checkout, with the authorized workspace read-only, no network, and a private temporary directory:

   ```sh
   "$F1_TOKEN_PYTHON" -I -B tools/openai-token-budget/count.py \
     --ranks "$F1_O200K_RANKS" --max-tokens 120 < "$AUTHORIZED_PROMPT_FILE"
   ```

4. Report the measured tokens, limit, and encoding. Exit 0 means the count is within budget, 1 means the count exceeds it, and 2 means setup or input failed. The count covers text up to 16 KiB. Chat message framing, tool schemas, outputs, billing and model quota each require their own measurements.
