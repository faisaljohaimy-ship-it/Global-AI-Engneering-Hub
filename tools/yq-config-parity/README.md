# yq configuration parity review

Use Mike Farah's official [yq v4.54.3 Linux x86-64 executable](https://github.com/mikefarah/yq/releases/tag/v4.54.3).
The project uses the [MIT license](https://github.com/mikefarah/yq/blob/f2944b823f84906a127dbd29e4c2a3e60c4e550e/LICENSE).
F1 obtains the executable privately and verifies SHA-256
`129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973`.

The adapter passes two bounded authorized sources to the fixed yq expression that emits values and typed node paths. Top-level
section keys must be strings. Bubblewrap exposes no input directories or network.
yq file and environment operations are disabled. Only the names of changed
top-level sections appear in the comparison output. This evidence covers the
read-only comparison mode and its synthetic fixtures.
