# Content MIME verification

The verifier uses Debian trixie amd64 `file` 1:5.46-5 and the same release of `libmagic1t64` and `libmagic-mgc`. The [upstream file source](https://github.com/file/file/tree/b310a0c2d3e4a1c12d579ad5c0266f1092a91340) is BSD-2-Clause-alike with additional component notices in [Debian's copyright metadata](https://metadata.ftp-master.debian.org/changelogs/main/f/file/file_5.46-5_copyright).

The package SHA-256 values were checked against Debian's trixie `Packages.xz`. Its digest and size matched the cleartext release metadata authenticated with Debian's archive keyring. No package installer ran. Extract only the indicated members into the private runtime directory and use the filenames below.

| Package | Package SHA-256 | Member to retain |
| --- | --- | --- |
| `file_5.46-5_amd64.deb` | `5b980b02a7d91aab9cb50c65ac7e059678a36d36ed626ec52506442f4501a1a7` | `usr/bin/file` as `file` |
| `libmagic1t64_5.46-5_amd64.deb` | `53f653873216b135570b42c423ea93825c008ac464780b4578e80ee424237a4e` | `usr/lib/x86_64-linux-gnu/libmagic.so.1.0.0` as `libmagic.so.1` |
| `libmagic-mgc_5.46-5_amd64.deb` | `1368da7c4c7dd10fb2f9ee3ed8a70801650c0c1d249a4076af15e2ddfbb14b46` | `usr/lib/file/magic.mgc` as `magic.mgc` |

The wrapper checks and stages the three exact runtime files, then calls `file --mime-type` with the explicit database and a private input snapshot. Run the fixture probe with networking disabled and the source mounted read-only:

```sh
python3 -I -B scripts/probe_mime_content_contract.py "$F1_FILE_RUNTIME"
```
