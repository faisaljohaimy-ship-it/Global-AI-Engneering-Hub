# WebAssembly reference-type validation

Compare one authorized WebAssembly module against WABT's normal feature settings or the same settings with reference types disabled. Disabling reference types also disables WABT features that depend on them. The check parses and validates a module without executing instructions. Browser, engine and production compatibility require separate evidence.

## Pinned Linux runtime

Verify the [official WABT 1.0.42 Linux x64 archive and publisher checksum](https://github.com/WebAssembly/wabt/releases/tag/1.0.42). Extract only wasm-validate. Verify the signed Debian trixie Release and package index, and compare the package hashes before extracting the remaining runtime files.

| Package | Version | Files placed in the runtime directory |
| --- | --- | --- |
| WABT | 1.0.42 | wasm-validate |
| Debian libc6 | 2.41-12+deb13u5 | ld-linux-x86-64.so.2, libc.so.6, libm.so.6 |
| Debian libstdc++6 | 14.2.0-19 | libstdc++.so.6 |
| Debian libgcc-s1 | 14.2.0-19 | libgcc_s.so.1 |

Copy the underlying files when the package uses versioned symlinks. The adapter verifies the byte count and SHA-256 of the complete ELF dependency closure. Bubblewrap mounts the verified runtime and one read-only module snapshot, clears the environment and isolates the network. The input is limited to one local .wasm file up to 512 KiB and validation has a 12-second timeout. The Linux sandbox is required for execution.

~~~sh
python3 tools/wasm-feature-profile/check.py --runtime /path/to/reviewed/runtime --workspace /path/to/authorized/workspace --module synthetic.wasm --profile forbid-reference-types
python3 scripts/probe_wasm_feature_profile.py /path/to/reviewed/runtime
~~~

Exit 0 means accepted, exit 1 means rejected by the validator, and exit 2 means refused input or unavailable validation. In the other profile, use allow-reference-types. Restrict this profile to synthetic fixtures or authorized internal build output. Treat broader advisory and deployment review separately. [WABT binary validator](https://github.com/WebAssembly/wabt/blob/ff0ef7e0009402740c805a9744c09b05be063e48/src/tools/wasm-validate.cc) · [Apache 2.0 license](https://github.com/WebAssembly/wabt/blob/ff0ef7e0009402740c805a9744c09b05be063e48/LICENSE) · [Debian advisory tracker](https://security-tracker.debian.org/tracker/source-package/wabt)
