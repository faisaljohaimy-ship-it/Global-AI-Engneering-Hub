---
name: inspect-ai-mock-scoring-review
description: Review the fixed Inspect AI scoring fixture using its built-in mock model and exact locked closure.
license: MIT
---

1. Confirm the request is for the fixed repository fixture in activation/tests/inspect_ai_mock_eval.py. Use the verified private CPython 3.13 environment for activation/locks/inspect-ai/requirements.lock and inspect-ai 0.3.289. Require the exact verified o200k_base tokenizer data already in a private cache. If either prerequisite is unavailable, report the check as unverified.
2. In the approved private no-network sandbox, use a clean environment and private HOME and TMPDIR. Point TIKTOKEN_CACHE_DIR to the verified private tokenizer cache and run the verified interpreter with -I -B on activation/tests/inspect_ai_mock_eval.py.
3. Require a passed JSON status with model mockllm/model. Report the two grades and accuracy, the sample time-limit result, and the intentional solver error. The scope is the fixed two-sample evaluation and its existing test solvers.
4. Keep the checked fixture and lock unchanged. Use only the fixture's built-in mock outputs and synthetic sample data.
