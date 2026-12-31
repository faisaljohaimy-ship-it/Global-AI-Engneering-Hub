# TypeScript standalone module check

This adapter uses the official [TypeScript 7.0.2 Linux x86-64 distribution](https://github.com/microsoft/TypeScript/releases/tag/v7.0.2),
with the compiler built from the [native source revision](https://github.com/microsoft/typescript-go/tree/2bd066d87f5bafd315be9f40889d0a60b9e58e0b)
under the [Apache-2.0 license](https://github.com/microsoft/typescript-go/blob/2bd066d87f5bafd315be9f40889d0a60b9e58e0b/LICENSE).

- Official platform tarball SHA-256 `7ecad6f67377e831856367ab062ef394f21506a611405bf8ac0ff039348637d3`
- Native `package/lib/tsc` SHA-256 `4f2de678286401759b3fb4475bafe35b8f32b4b3a07d92642bbf37eadc9b34a4`

The check snapshots up to 64 KiB of one authorized TypeScript file and reads
only the compiler and shipped declaration libraries from the verified archive.
It invokes fixed strict `tsc --noEmit` in a no-network sandbox, with configuration,
reference expansion and external type roots disabled. Candidate TypeScript is
never executed. This qualification covers the listed local synthetic cases.

The compiler honors line-level suppression directives such as `@ts-ignore`.
The adapter refuses a file-wide `@ts-nocheck` directive. Exit 0 means tsc
reported no unsuppressed diagnostics for this isolated module.
