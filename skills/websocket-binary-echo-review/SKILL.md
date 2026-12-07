---
name: websocket-binary-echo-review
description: Verify WebSocket upgrade, binary echo and bounded message rejection on a synthetic local loopback connection.
license: BSD-3-Clause
---

1. Choose a synthetic 1–64 byte fixture and set its expected result to `echo` or `oversize`. Keep it directly within an approved workspace.
2. Run the [pinned WebSocket checker](../../tools/websocket-loopback-contract/README.md) with the authorized wheel and runtime.

   ```sh
   python3 -I -B tools/websocket-loopback-contract/check.py --workspace "$AUTHORIZED_FIXTURES" \
     --fixture binary.json --wheel "$F1_WEBSOCKETS_WHEEL"
   ```

3. Report the protocol upgrade status, byte count, observed outcome and close code. Base the conclusion on the fixed synthetic endpoint.
