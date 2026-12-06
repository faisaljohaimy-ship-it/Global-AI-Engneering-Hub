---
name: platformdirs-xdg-review
description: Audit a fixed Unix platformdirs XDG contract for data, configuration, cache, and state paths.
---

For an explicit platformdirs XDG path audit, use
`tools/platformdirs-xdg-contract/check.py` with the reviewed wheel.
Compare the override and fallback profiles. Report the four synthetic paths
and any mismatch between their versioned suffixes and expected roots.

Use the supplied fixture and reviewed runtime. The contract does not inspect
a user's home directory or create directories. Ask for a separate scope for
actual workstation configuration or runtime and media path validation.
