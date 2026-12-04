# TOML syntax and version validation

Check one authorized TOML snapshot of up to 128 KiB using Tombi `1.11.4`. The CLI selects TOML 1.0 or 1.1 explicitly. It rejects input schema and configuration directives. Exit 1 returns diagnostic codes and positions with original file coordinates. The tool keeps paths, settings and raw diagnostics out of its output.

Use the official Linux x86-64 musl release archive with SHA-256 `6f9146498d2c3f8a1db9a4ea5b3b3e32ab1000c53d9392b6141aafc0c22d0b6b`. Extract only `tombi-cli-1.11.4-x86_64-unknown-linux-musl/tombi` to private storage. The adapter checks executable SHA-256 `9e13c08a3629910465451f5dbfe89423c30094ab2bf3f53419c3a58be6fff22b` and binds the checked bytes read-only in a networkless Bubblewrap namespace. The sandbox uses an empty cache and project environment, with only the staged executable and private runtime mounts.

[Official release asset](https://github.com/tombi-toml/tombi/releases/download/v1.11.4/tombi-cli-1.11.4-x86_64-unknown-linux-musl.tar.gz) · [MIT license](https://github.com/tombi-toml/tombi/blob/3130f2817b87e66cf2e19c48946209c1623b6549/LICENSE) · [TOML version contract](https://github.com/tombi-toml/tombi/blob/3130f2817b87e66cf2e19c48946209c1623b6549/docs/src/routes/docs/reference/toml-versions.mdx)

```sh
python3 -I -B scripts/probe_tombi_toml_syntax.py /path/to/reviewed/tombi
```
