---
name: cpp-saturating-arithmetic-review
description: Review fixed C++ signed 32-bit saturating addition behavior with GoogleTest and explicit data-only examples.
license: MIT
---

1. Confirm the request concerns synthetic saturating addition. Use a local JSON array of three-integer examples: left input, right input, expected result. Include the upper and lower 32-bit edges.
2. Verify the pinned GoogleTest source release and approved local Debian C++17 compiler. In a read-only, no-network sandbox with a 35-second limit, run python3 -I -B tools/googletest-saturation/check.py GOOGLETEST_ARCHIVE WORKSPACE CASES_JSON. It compiles only the fixed F1 fixture and reviewed GoogleTest sources.
3. Report the evaluated case count and native assertion failures. Exit 0 accepts all examples, exit 1 identifies a failed assertion, and exit 2 means invalid scope, data, archive or compiler invocation.
4. The check uses the bundled implementation. It does not compile arbitrary project C++ or establish behavior on another toolchain.
