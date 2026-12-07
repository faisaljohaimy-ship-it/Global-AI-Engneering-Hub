# Offline certificate chain verification

The verifier uses the Debian trixie-security amd64 packages for [OpenSSL 3.5.10](https://github.com/openssl/openssl/tree/938b2b47eb2a7c2d12fd0f23aa14b560249883ca), licensed under [Apache-2.0](https://github.com/openssl/openssl/blob/938b2b47eb2a7c2d12fd0f23aa14b560249883ca/LICENSE.txt). The version is `3.5.10-1~deb13u1` for both packages.

The official Debian security `Packages.xz` digest was validated against signed `trixie-security` metadata with the distribution archive keyring. Package hashes came from that authenticated index. Extract only the listed members into a private directory without installing or running package scripts.

| Package | Package SHA-256 | Members to retain |
| --- | --- | --- |
| `openssl_3.5.10-1~deb13u1_amd64.deb` | `e525d011b6f9911b831260b9204e421c0fc1c3bf007b0070d4928ee7f7f4b890` | `usr/bin/openssl` as `openssl` |
| `libssl3t64_3.5.10-1~deb13u1_amd64.deb` | `0637cf06d62cb22ef7b285b2e9b43a2ad6c27efcd6cc477e4b17115ded573031` | `usr/lib/x86_64-linux-gnu/libssl.so.3` and `libcrypto.so.3` |

The wrapper verifies and stages those exact runtime files. It supplies one explicit trust root and disables default CA files, directories and stores. This qualification covers the bounded offline certificate workflow. The Debian advisories found for the exact version describe DTLS endpoints and large EVP encoding operations, neither of which this workflow runs.

Run the fixture probe with networking disabled and the source mounted read-only:

```sh
python3 -I -B scripts/probe_certificate_chain_review.py "$F1_OPENSSL_RUNTIME"
```

The probe uses disposable synthetic certificate keys. It deletes them before running verification.
