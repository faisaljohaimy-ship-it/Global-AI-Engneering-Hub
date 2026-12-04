---
name: json-payload-contract-review
description: Audit one JSON payload against a reviewed local JSON Schema using Ajv. Use for a payload compatibility question, not an API version comparison.
license: MIT
---

1. Confirm the schema and payload are authorized synthetic or redacted workspace files. Use a reviewed draft-07 schema with local references and reviewed patterns. Restate the expected types and required fields.
2. Confirm the private runtime matches the versions and archive integrities in the Ajv evidence record. In a read-only, no-network sandbox with a five-second time limit, run node tools/ajv-json-contract/validate.cjs RUNTIME_DIR WORKSPACE SCHEMA_JSON PAYLOAD_JSON.
3. Report the exit code. Exit 0 means the sample matches the schema. Exit 1 identifies the first failing keyword and JSON Pointer. Exit 2 covers unusable inputs, schemas or the runtime. Keep payload values out of the report.
4. When checking a change, include a synthetically invalid sample to demonstrate that the schema detects the expected mismatch. Leave source files unchanged.
