# Synthetic MessagePack message framing

Validate a small MessagePack batch through the official packer and incremental decoder. The checker accepts one UTF-8 JSON fixture with one to four records, then generates fixed MessagePack arrays. Each message preserves its integer sequence, text kind, nullable integer reading, Boolean state and binary payload. The checker verifies decoded types, consumed byte offsets, and byte-for-byte re-encoding. A selected truncated-tail fixture returns the complete prefix and reports an incomplete final frame.

```json
{
  "synthetic_fixture": "f1-msgpack-message-framing-v1",
  "chunk_size": 7,
  "variant": "complete",
  "messages": [
    {"seq": 1, "kind": "sample", "reading": -1, "active": true, "payload": [0, 255]},
    {"seq": 2, "kind": "event", "reading": null, "active": false, "payload": []}
  ]
}
```

Use increasing integer sequence numbers from 0 to 65,536, either `sample` or `event` kinds, integer readings from −65,536 to 65,536 or null, Boolean activity and up to eight integers from 0 to 255 per binary payload. Chunk size is 1–16 bytes. The supported variants are `complete` and `truncate-last`. Exit 0 confirms a complete match, exit 1 reports the controlled incomplete final frame and exit 2 refuses unsupported input or an unavailable runtime.

The checker encodes all frames from approved synthetic fields. It accepts no user-supplied MessagePack, external files or custom decoding hooks. The wheel stays zipped, the pure-Python backend is selected explicitly, and the compiled backend remains unused. The wrapper verifies the exact wheel and reviewed Debian CPython 3.13 on Linux x86-64, then runs the worker in a read-only Bubblewrap sandbox with fresh namespaces and bounded resources.

```sh
/usr/bin/python3.13 -I -S -B tools/msgpack-message-framing/check.py \
  --workspace /approved/fixtures --wheels /approved/wheels selected.json
/usr/bin/python3.13 -I -S -B scripts/probe_msgpack_message_framing.py --wheels /approved/wheels
```

Retain the Apache-2.0 notice in the official msgpack 1.2.4 wheel. [Official wheel release](https://pypi.org/project/msgpack/1.2.4/) · [Pinned upstream license](https://github.com/msgpack/msgpack-python/blob/a284599c6e2ddb71459f3457a846022d3774ac30/COPYING) · [MessagePack specification](https://github.com/msgpack/msgpack/blob/master/spec.md)
