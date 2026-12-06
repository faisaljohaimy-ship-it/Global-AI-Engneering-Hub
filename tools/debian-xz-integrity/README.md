# Bounded XZ stream integrity

Use Debian trixie amd64 [XZ Utils 5.8.1](https://github.com/tukaani-project/xz/tree/a522a226545730551f7e7c2685fab27cf567746c) packages `xz-utils` and `liblzma5` at `5.8.1-1+deb13u2`. Debian's package notices identify the Linux `xz` and liblzma components as 0BSD, with separate notices for bundled scripts and ancillary files. No Debian package installer runs.

Package hashes come from the `main/binary-amd64/Packages.xz` index. Its hash and byte count were verified against Debian's archive-keyring signed trixie `InRelease`. Extract only the selected member from each verified package into the private runtime.

| Debian package | SHA-256 | Runtime member |
| --- | --- | --- |
| `xz-utils_5.8.1-1+deb13u2_amd64.deb` | `66b060ef2f09722c947ba019da5e9a63f6bac9d7bf90b32339a72c0390acc53f` | `usr/bin/xz` as `xz` |
| `liblzma5_5.8.1-1+deb13u2_amd64.deb` | `b38acab30f295bf1066a6632e31cbd0a1980f2924b38040cda131d5dea5384ec` | `usr/lib/x86_64-linux-gnu/liblzma.so.5.8.1` as `liblzma.so.5` |

The wrapper checks the executable and decoder library digests, limits compressed input to 8 MiB, sets XZ's decoder memory cap to 16 MiB and terminates the child if decoded bytes exceed the operator's cap. It hashes the output incrementally. Run the isolated synthetic probe with networking disabled and the checkout read-only:

```sh
python3 -I -B scripts/probe_xz_stream_integrity.py "$F1_XZ_RUNTIME"
```
