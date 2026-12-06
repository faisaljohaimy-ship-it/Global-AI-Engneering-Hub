---
name: typescript-module-type-review
description: Audit semantic types in one standalone TypeScript module with pinned strict tsc and no emitted code.
---

1. Confirm one authorized standalone TypeScript implementation file. Use the [reviewed TypeScript Linux archive](../../tools/typescript-module-check/README.md).
2. Run `python3 tools/typescript-module-check/check.py --archive <reviewed-tarball> --workspace <authorized-dir> --entry <relative-file.ts>`.
3. Report TypeScript diagnostics and their locations. The compiler honors line-level directives such as `@ts-ignore`. Exit 0 means it reported no unsuppressed diagnostics. Exit 1 reports diagnostics. Exit 2 indicates unavailable or unsupported input, including a file-wide `@ts-nocheck` directive.
4. Keep conclusions to this file with ES2022 libraries and strict checking. Project configuration, ambient types, imported modules and runtime behavior require separate checks.
