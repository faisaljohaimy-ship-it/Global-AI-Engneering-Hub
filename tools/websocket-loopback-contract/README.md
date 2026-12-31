# WebSocket binary echo contract

Open one WebSocket client and server on a fresh IPv4 loopback network namespace. The test verifies the HTTP `101` upgrade and exact binary echo for a message of up to 32 bytes. A larger fixture message reaches the local server and results in WebSocket close code `1009`, observed at both ends. A normal echo closes with code `1000`.

## Input and replay

Use one approved synthetic UTF-8 JSON fixture up to 2048 bytes. Choose 1–64 integer bytes in the range 0–255. Set the expected result to `echo` or `oversize`.

```json
{"bytes":[0,128,255],"expected":"echo"}
```

Obtain the official pure Python wheel in [requirements.lock](requirements.lock) and use the reviewed Linux CPython 3.12.14, bubblewrap, and `prlimit` runtime. [Official websockets wheel](https://pypi.org/project/websockets/17.4/#files)

```sh
python3 -I -B tools/websocket-loopback-contract/check.py --workspace "$AUTHORIZED_FIXTURES" \
  --fixture binary.json --wheel "$F1_WEBSOCKETS_WHEEL"
python3 -I -B scripts/probe_websocket_loopback_contract.py --wheel "$F1_WEBSOCKETS_WHEEL"
```

Exit 0 means the endpoint behavior matched the expectation. Exit 1 means the observed echo or size rejection differed from the supplied expectation. Exit 2 means the input, artifact, namespace, upgrade or runtime checks did not produce a conclusive result. The report records the byte count, protocol upgrade status, close code, and verdict.

## Runtime boundary

The adapter builds its own loopback URI from the ephemeral port allocated by the kernel. It verifies the network namespace, IPv4 addresses at both ends, and that `lo` is the sole interface. The fixture contains only its byte list and expected result. Proxy use, compression negotiation and background pings are disabled. The replay uses one connection and one synthetic binary message per accepted fixture.

The reviewed upstream version is websockets `17.4` at source commit `625a59ed613ac60e60d577dd64b8641d59ecb2b1`. Its BSD-3-Clause notice and the tested pure wheel are pinned in the evidence. [Official release](https://github.com/python-websockets/websockets/releases/tag/17.4) · [Publisher license](https://github.com/python-websockets/websockets/blob/625a59ed613ac60e60d577dd64b8641d59ecb2b1/LICENSE)
