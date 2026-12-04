# uv offline dependency resolution review

Use the official [uv 0.13.13 Linux x86-64 musl release](https://github.com/astral-sh/uv/releases/tag/0.13.13).
uv is distributed under
[MIT](https://github.com/astral-sh/uv/blob/f213d1e48907decaf429002021f5f8a0c282c074/LICENSE-MIT)
or [Apache-2.0](https://github.com/astral-sh/uv/blob/f213d1e48907decaf429002021f5f8a0c282c074/LICENSE-APACHE)
by Astral and contributors, including the copyright holders in the pinned license.

- Release archive SHA-256 `926d1122d4033fc7ff0d710d65430d98fdb2fad1fd527ee7fb78ad244910a271`
- Executable SHA-256 `fa55e76764dec9d59abec08361c034f6a01ee614bdc65c593e90efffc4a38233`

The adapter verifies a bounded regular executable file and passes a
read-only copy of the verified bytes to the sandbox. It reads up to
32 exact input requirements and gives them to
uv on standard input. The sandbox uses the base Python installation
and its resolved interpreter, including when launched from an external
virtual environment. The external virtual environment and its installed
packages stay outside the sandbox. The solver sees only the reviewed
executable, base Python runtime and reviewed wheel files. The fixed compile invocation disables
network access, source builds, package indexes, external configuration and
interpreter downloads. Direct dependency references in wheel metadata are
outside the supported scope.
