# EditorConfig text policy review

Use the official [EditorConfig Checker v4.0.2 Linux x86-64 release](https://github.com/editorconfig-checker/editorconfig-checker/releases/tag/v4.0.2).
Max Strübing and contributors distribute it under the
[MIT license](https://github.com/editorconfig-checker/editorconfig-checker/blob/0adfdb012938ada0cf563a40f2fceaf9466290ca/LICENSE).

- Release archive SHA-256 `44efaef3ed14c6ab52eb87481d78e5e5c204796dccf26e2f4598a61ba17f8003`
- Executable SHA-256 `8f9e46a6a341e2ea7b01ee25ed7fb6d1efdcc2078e7502c769a609408a37dfb7`
- Release SPDX SBOM SHA-256 `0198e67e8cce5bca0653a0e79c4f5b78b77c1890fa64a1580ed87c519fc7e93b`

The adapter verifies that one approved UTF-8 file is selected, then checks a
bounded read-only snapshot and the explicitly selected policy, preserving their
relative location. A fixed checker configuration and network-isolated sandbox
keep adjacent tool and nested project configurations out of this operation.
The check refuses inline suppression directives and never uses fix mode.
