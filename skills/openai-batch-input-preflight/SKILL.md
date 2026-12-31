---
name: openai-batch-input-preflight
description: Check a user-authorized synthetic OpenAI Batch JSONL request file offline for row shape, unique IDs, and the selected endpoint. Use for explicit OpenAI Batch input envelope validation or فحص ملف إدخال OpenAI Batch الاصطناعي.
---

# OpenAI Batch input preflight

Use only with an explicitly approved, synthetic JSONL file under the current project directory. Ask for the file and target endpoint when either is missing. Run the local checker once with those explicit inputs.

```sh
python3 /path/to/f1/tools/openai-batch-input-preflight/validate_batch_input.py \
  --synthetic --endpoint /v1/responses -- sample.jsonl
```

Use the reported row number and reason to locate a rejected envelope. Keep IDs, model values, body contents, files, and credentials out of the response and evidence. A pass covers the documented local envelope subset only. The tool leaves the file unchanged and never prepares an upload, starts a batch, calls the API, or validates endpoint-specific bodies.
