# OpenAI o200k_base text budgets

This F1 entrypoint uses [tiktoken 0.14.0](https://github.com/openai/tiktoken/tree/4e71bbe0c078468e00fefbf94b39849389f346e5), published under the MIT license by OpenAI and Shantanu Jain. Its only input text comes from standard input in an authorized local workspace.

| Runtime input | Verified SHA-256 |
| --- | --- |
| [CPython 3.12 Linux x86_64 wheel](https://pypi.org/project/tiktoken/0.14.0/#files) | `7896eea257fe497a2b7134474d909156c6744ce8da35bce88011a960e008aa0d` |
| [o200k_base ranks](https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken) | `446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d` |

The rank hash is pinned by [OpenAI's encoding implementation](https://github.com/openai/tiktoken/blob/4e71bbe0c078468e00fefbf94b39849389f346e5/tiktoken_ext/openai_public.py). The [immutable ranks mirror used for the fixture](https://github.com/zurawiki/tiktoken-rs/blob/8ce2f09511fb7762decd347b44b6ac463e60e75a/tiktoken-rs/assets/o200k_base.tiktoken) yielded the same bytes.

Verify both hashes before provisioning a private virtual environment. Install the verified wheel with `pip install --no-index --no-deps /path/to/tiktoken-0.14.0-cp312-cp312-manylinux_2_28_x86_64.whl`. This installation supports the wrapper's one cached encoding and raw-text count. The wrapper verifies the ranks again, supplies a private cache entry, and works in an isolated network namespace.

Use the same environment's Python to run `scripts/probe_prompt_token_budget.py /path/to/o200k_base.tiktoken`. The probe exercises a bilingual synthetic input on both sides of its token limit and rejects invalid UTF-8.
