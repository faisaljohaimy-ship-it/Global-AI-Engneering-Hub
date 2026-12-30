---
name: click-option-contract-review
description: Verify Click typed option parsing and usage exits on a fixed local command fixture.
---

Use `tools/click-option-contract/check.py` for an explicit Click option parsing
audit. Select one documented local fixture and provide the expected structured
result. Compare Click's actual parsed options or recognized usage diagnostic
with the expectation.

The reviewed fixture covers defaults, integer bounds, available choices, paired
flags, repeated tags and input errors. Runtime checks of real applications,
shell commands and arbitrary argv are outside this contract.
