# Ruff Python name lint

Use the official [Astral Ruff 0.17.6 release](https://github.com/astral-sh/ruff/releases/tag/0.17.6)
and its Linux x86-64 manylinux wheel. Ruff uses the
[MIT license](https://github.com/astral-sh/ruff/blob/a7ba68b4919e56b6af949a42b2da38fe4eec67a9/LICENSE)
with attribution to Charles Marsh and contributors. F1 obtains the executable
privately from the wheel.

- Wheel SHA-256 `aa3b08254a732acba246891089a152c47c5733dc36b8ecb76ce8602f8326e5e4`
- Executable SHA-256 `8fb6a01bcc4c3e610aeb445642d4dbd928889bb0aee66aad50bbf9606414757d`

The distribution has no Python dependencies. Use the wheel hash in
`requirements.lock` to verify the artifact before extracting its
`ruff-0.17.6.data/scripts/ruff` executable. The adapter reads at most 256 KiB
of UTF-8 source from one authorized file and supplies it on standard input.
Bubblewrap exposes only Ruff, the dynamic system libraries, devices, and
temporary storage. The selected source does not enter the sandbox filesystem.

The check covers F401 and F821 with fixes and caching disabled. The official
release provides the analyzer. The F1 receipt qualifies bounded offline stdin
lint, including refusal of file paths that resolve outside the authorized
workspace.
