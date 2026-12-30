# Offline Zstandard frame verification

The verifier uses [Meta Zstandard v1.6.0](https://github.com/meta/zstd/releases/tag/v1.6.0) at commit `916e8e70b33317d469a41ee837e47317807815c8`. The upstream [BSD-3-Clause license](https://github.com/meta/zstd/blob/916e8e70b33317d469a41ee837e47317807815c8/LICENSE) applies to this qualification. The program accepts one bounded `.zst` file, a maximum decoded size and an expected SHA-256. It decodes in memory and emits only verification metadata.

## Reviewed runtime

- Source archive `zstd-1.6.0.tar.gz` SHA-256 `2ba599ae2a257976278e7e71e998433a387bfd18aa7b78678229fd5d84f5e9b8`. Verify against the publisher checksum and the release asset digest before using it.
- In a sandbox with network disabled, a read-only root and one writable build directory, unpack only the verified source archive's `zstd-1.6.0/lib/`, `LICENSE` and `COPYING` into the authorized build directory. Build the library with Debian Linux x86-64 GCC `14.2.0-19` and GNU Make `4.4.1`:

  ```sh
  make -C zstd-1.6.0/lib -j2 libzstd ZSTD_LEGACY_SUPPORT=0 ZSTD_LIB_DICTBUILDER=0 CPPFLAGS_DYNLIB=
  ```

- The reviewed `zstd-1.6.0/lib/libzstd.so.1.6.0` SHA-256 is `2d490a5f7cef99f1af97ca19df604b3d3cae5433b56d4bf18836fdd3032ad8ef`. A clean second build under a separate path produced identical bytes. Use a read-only path to the actual library file. An exact build match is required before loading it.
- Run the acceptance fixtures in a read-only, no-network workspace:

  ```sh
  python3 -I -B scripts/probe_zstd_artifact_verification.py "$F1_ZSTD_LIBRARY"
  ```

The parser accepts standard frames that declare decoded size. It limits input to 8 MiB and output to the lesser of the explicit byte cap and 16 MiB. Concatenated, truncated and oversized frames fail. Keep the runtime binary private to the sandbox.
