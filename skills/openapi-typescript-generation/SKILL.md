---
name: openapi-typescript-generation
description: Generate local TypeScript declarations from a reviewed OpenAPI contract and type-check a consumer against them.
license: MIT
---

1. Confirm you may read the standalone OpenAPI JSON document and consumer source. Use synthetic or redacted input with document-local references.
2. In a no-network sandbox, verify the private openapi-typescript 7.13.0 installation and its TypeScript peer against the evidence pins. Run node tools/openapi-types/generate.mjs RUNTIME_DIR WORKSPACE SPEC_JSON with a five-second limit. Capture stdout as a declaration file in temporary storage and stop on exit 2.
3. Compile only a bounded consumer with the pinned TypeScript compiler and --strict --noEmit. Record whether the consumer accepts the generated types. Use a synthetic mismatched input to verify that the compiler rejects an incompatible value. Keep generated output in the temporary directory.
4. Report the operation or schema checked and the compiler diagnostic code when it fails. This checks compile-time shape and may not detect a breaking API change or validate a live payload.
