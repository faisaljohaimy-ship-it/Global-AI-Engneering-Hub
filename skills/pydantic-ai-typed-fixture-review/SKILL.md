---
name: pydantic-ai-typed-fixture-review
description: Review the fixed Pydantic AI typed sensor-tool fixture using its scripted local model and exact locked closure.
license: MIT
---

1. Confirm the request is for the fixed repository fixture in activation/tests/pydantic_ai_typed_tool.py. Use the independently verified private CPython 3.13 environment for activation/locks/pydantic-ai/requirements.lock and pydantic-ai-slim 2.68.0. If the bound closure is unavailable, report the check as unverified.
2. In the approved private no-network sandbox, use a clean environment and private HOME and TMPDIR. Set PYDANTIC_AI_NO_BANNER=1 and run the verified interpreter with -I -B on activation/tests/pydantic_ai_typed_tool.py. The fixture sets provider requests off and uses its scripted FunctionModel.
3. Report the package version and each of the six fixture outcomes. Check typed output, one correction, invalid-output refusal, timeout, request-limit refusal, and permission refusal. Require a passed JSON status with provider_requests_allowed false before recording success.
4. Keep the checked source and lock unchanged. Use the fixed sensor records and scripted calls supplied by the fixture.
