---
name: engineering-mock-bridge
description: Verify seven engineering roles against a pinned private synthetic MCP and A2A fixture using Hub task coordination.
---

1. Discover this capability with `python3 hub.py capabilities --query engineering-mock-bridge` at the reviewed Hub revision.
2. Supply an independently verified, private fixture outside Git and a separate owner-only state directory. Use a trusted Node.js 24+ executable on PATH. The manifest lists the only accepted fixture files and their SHA-256 digests.
3. Run `python3 -m engineering_os.mock_bridge --runtime PRIVATE_FIXTURE --state-dir PRIVATE_STATE` from the Hub checkout.
4. Inspect the local result, role leases and checkpoint. The adapter uses synthetic loopback services and a clean child environment. Keep enterprise activation disabled.
5. Follow [the operating-system integration notes](../../docs/specs/operating-system/engineering-mock-bridge.md) for boundaries, evidence and rollback.
