# CUE replica capacity contract

Use the official [CUE v0.18.0 Linux x86-64 executable](https://github.com/cue-lang/cue/releases/tag/v0.18.0).
The [pinned upstream source](https://github.com/cue-lang/cue/tree/81b90d2963ed1d60b99306e45507fe6d73f37bb5)
is distributed under [Apache-2.0](https://github.com/cue-lang/cue/blob/81b90d2963ed1d60b99306e45507fe6d73f37bb5/LICENSE).

- Release archive SHA-256 `6f763cc20c42174344fbead70737714d63a50c3fa7ec71179e67974c4f9c5f81`
- Executable SHA-256 `602b58e9e6573f5b0523dd7584027341ce70c6d397b75cb8b50913f4c008e296`

The adapter reads at most 32 KiB from one authorized JSON file. It rejects
duplicate JSON keys, then gives CUE a fixed local schema and parsed JSON data
through read-only isolated copies. Bubblewrap removes network access and
CUE uses an empty home and a disabled registry. The F1 receipt qualifies
cross-field validation on private synthetic fixtures.
