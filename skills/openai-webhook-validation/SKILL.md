---
name: openai-webhook-validation
description: Verify the official OpenAI SDK rejects a changed webhook body before accepting an event, using an offline synthetic fixture.
license: MIT
---

1. Confirm the task is a local review of event verification. The SDK must receive the original body and webhook headers, and application event handling must wait for the awaited verification result.
2. Verify the pinned OpenAI Node SDK package in the local evidence. In a read-only, no-network sandbox with a five-second time limit, run node tools/openai-webhook/verify-fixture.cjs RUNTIME_DIR. It generates ephemeral fixture-only inputs and refuses network calls.
3. Record whether the SDK accepts the signed synthetic event, rejects the changed body and reports zero network requests. Do not log a webhook body, signing material or signature. A fixture pass verifies local SDK behavior only.
4. For a bounded source review, identify the earliest application side effect and confirm the raw body is verified first. Testing an actual delivery or altering account settings requires a separate request.
