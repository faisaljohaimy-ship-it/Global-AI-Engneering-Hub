# Origin and limits

This tool adapts the OpenAI Cookbook's `is_valid_notebook` workflow from [.github/scripts/check_notebooks.py](https://github.com/openai/openai-cookbook/blob/dfd760b4de0bd175b51ad05b9b5260c36dfea09c/.github/scripts/check_notebooks.py) at commit `dfd760b4de0bd175b51ad05b9b5260c36dfea09c`. The repository license is [MIT, Copyright (c) 2025 OpenAI](https://github.com/openai/openai-cookbook/blob/dfd760b4de0bd175b51ad05b9b5260c36dfea09c/LICENSE). The upstream validator demonstrates notebook file validation in the publisher's documentation workflow.

The F1 variant reviews only explicit paths under the current project root. It removes the Git subprocess, parses the original JSON without converting it, checks Notebook v4 against the Jupyter schema, and reports paths without echoing cell content. It rejects unsupported versions, non-finite JSON numbers, duplicate JSON keys, and missing or duplicate modern cell IDs. It does not start a kernel, modify a notebook, or contact a provider.

The optional runtime is the locked Jupyter `nbformat` distribution, licensed BSD-3-Clause. Use the reviewed wheel closure in `requirements.lock` to prepare an isolated environment. Validation itself is read-only and offline, with no credentials or provider cost. The synthetic proof covers Linux x86_64 and Python 3.12, not a native skill session.

## Reproduce the isolated acceptance

The publisher's [notebook workflow](https://github.com/openai/openai-cookbook/blob/dfd760b4de0bd175b51ad05b9b5260c36dfea09c/.github/workflows/validate-notebooks.yaml) invokes its original validator in Python 3.12. F1 keeps that publisher evidence separate from the acceptance output in `notebook-qualification.json`.

From this tool directory, prepare a project-owned virtual environment with `uv venv --python 3.12 /absolute/path/to/notebook-venv`. Run `uv pip sync --python /absolute/path/to/notebook-venv/bin/python --require-hashes --only-binary :all: --default-index https://pypi.org/simple requirements.lock` only as an authorized setup step. Run `acceptance.py` using that Python with network isolation, read-only access to the tool files and a writable temporary fixture directory. Each fixture has an expected exit code. The recorder compares the input digests and checks that the code-cell canary never runs.
