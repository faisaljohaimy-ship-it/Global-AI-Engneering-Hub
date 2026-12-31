# esbuild bundle budget

This check uses just the esbuild Linux x86-64 executable from the published
`@esbuild/linux-x64@0.28.2` package. Evan Wallace distributes esbuild under the
[MIT license](https://github.com/evanw/esbuild/blob/609683d892977362a0f99026cb74b96263d728a9/LICENSE.md).
The executable is obtained privately. F1 does not bundle it or run npm lifecycle
scripts. The [upstream v0.28.2 release](https://github.com/evanw/esbuild/releases/tag/v0.28.2)
provides the compiler. F1's budget check and synthetic acceptance are local.

Install the exact package with lifecycle scripts disabled in a private directory.
Verify the published tarball's integrity and the extracted executable before use.

- Package integrity `sha512-4xTZr1FUmSoQW4XIWmit3tzQrUTZM+N3P0XV8xROKYF50XfI7xeO90+1bZvNwxIufQ9hDQVRJH5YhgPVF8A/HQ==`
- Executable SHA-256 `e1698a3d5c6c0798fee4fd3b5cc816651f460c63d390a7a26ea4beb0b1884100`

The check requires Python 3.11+ and bubblewrap on Linux. The compiler sees just
the authorized source directory and the verified executable, both read-only,
plus its private temporary storage and devices. It runs without network,
credentials, or custom plugins. The reported size is the number of bytes in the
minified ES2022 browser bundle produced by esbuild.
