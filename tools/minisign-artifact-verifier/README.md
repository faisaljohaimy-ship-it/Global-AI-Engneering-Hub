# Offline Minisign artifact verification

[Minisign 0.12](https://github.com/jedisct1/minisign/releases/tag/0.12) is an [ISC-licensed](https://github.com/jedisct1/minisign/blob/b85e15d45ac9eab34e44596fd309f5b07db9545c/LICENSE) verifier from Frank Denis and contributors. The signed publisher tag resolves to `b85e15d45ac9eab34e44596fd309f5b07db9545c`. The release archive contains the Linux x86-64 executable at `minisign-linux/x86_64/minisign`.

The publisher key is `RWQf6LRCGA9i53mlYecO4IzT51TGPpvWucNSCh1CBM0QTaLn73Y7GFO3` from the [pinned release README](https://github.com/jedisct1/minisign/blob/b85e15d45ac9eab34e44596fd309f5b07db9545c/README.md) and the [publisher site](https://jedisct1.github.io/minisign/). During qualification, system OpenSSL verified both Ed25519 signatures before any extracted binary ran. The archive's detached signature covers its BLAKE2b-512 digest and its signed release comment. The verified Minisign executable also confirmed the publisher signature locally.

| Item | SHA-256 |
| --- | --- |
| `minisign-0.12-linux.tar.gz` | `9a599b48ba6eb7b1e80f12f36b94ceca7c00b7a5173c95c3efc88d9822957e73` |
| `minisign-0.12-linux.tar.gz.minisig` | `d3344ef3b451db9a3ef00e3e443bf1ce90056ebec7121997f217810ddb104769` |
| `minisign-linux/x86_64/minisign` | `2c74dffcc1c9a5ee55957c60971998ace2b89f22585631594ec2152c588af8db` |

Keep the reviewed binary read-only. The wrapper validates its digest before calling fixed `-V -H -q` verification arguments over bounded snapshots. An independently trusted key is required for each artifact audit. The publisher key above authenticates the tool download.

Run the synthetic acceptance check in a sandbox with networking disabled, a read-only checkout and private temporary storage:

```sh
python3 -I -B scripts/probe_minisign_artifact_verification.py "$F1_MINISIGN"
```

The acceptance script uses disposable synthetic keys and removes them before testing the verifier.
