# Synthetic QR matrix fixture

The checker runs qrcode 8.2, pinned to the publisher's wheel SHA-256. It
encodes one of two short built-in alphanumeric fixtures in memory. Both use a
version 1 QR symbol, error correction level M, mask pattern 2 and a four-module
quiet zone. The 29-by-29 module grid is hashed as bytes of 0 and 1 in row order.

```sh
/usr/bin/python3.13 -I -B tools/qrcode-matrix-contract/check.py \
  --wheel /approved/wheels/qrcode-8.2-py3-none-any.whl <<'JSON'
{"fixture":"alpha","expected_sha256":"fb2b23181de90557911007c2781636a26707523521cbd9f45123cf77739dbd96"}
JSON
```

Allowed fixture names are `alpha` and `beta`. The checked grid includes three
finder patterns, the quiet zone, timing modules, two format words and the
fixed dark module. Exit 0 means the structure and digest match, 1 reports a
matrix mismatch, and 2 records a refused request or runtime. Replay the
acceptance cases with `scripts/probe_qrcode_matrix_contract.py`.

F1's existing Governor restricts the worker to the fixed fixture directory
in a read-only namespace with network and socket access disabled. This is a
matrix contract. Camera decoding, print quality and image rendering require
separate evidence.
