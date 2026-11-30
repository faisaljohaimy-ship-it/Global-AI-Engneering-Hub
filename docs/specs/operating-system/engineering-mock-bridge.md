# Synthetic engineering bridge

## Decision

Use a small standalone Hub CLI over the existing `engineering_os.orchestration.TaskStore` contract. Its discovery entry is a local skill indexed by `hub.py capabilities`. The public Hub carries the glue, role mappings and source digests. The reviewed fixture and task state stay in separate private directories outside Git. The existing Node orchestrator owns execution, retries, MCP calls and A2A handoffs.

The descriptor pairs each fixture role with its Hub specialist and its existing TaskStore coordination role. The bridge validates all seven bindings and the exact fixture file set against the pinned SHA-256 values. The reviewed byte snapshot is copied to a temporary directory for execution. The CLI accepts two local directories and runs two fixed synthetic scenarios. It has no public engine grant, tenant, endpoint, prompt, model or activation input.

## Running the verified fixture

Use a trusted Node.js 24+ installation on PATH and a sandbox that permits loopback. Supply an owner-only fixture directory and a separate owner-only state directory, both outside Git.

```sh
python3 hub.py capabilities --query engineering-mock-bridge
python3 -m engineering_os.mock_bridge --runtime "$FIXTURE_DIR" --state-dir "$STATE_DIR"
GAIE_MOCK_TEST_RUNTIME="$FIXTURE_DIR" python3 -m unittest tests.test_mock_bridge
```

The bridge creates an isolated run directory. Hub task routing and leases cover the seven role records. The runtime executes a seven-way synthetic concurrency scenario and a dependency, handoff and resume scenario. On success the bridge submits evidence digests for independent review and writes a private checkpoint. Each execution has its own state and temporary fixture, and it leaves the original fixture intact. A child failure records failed leases and a private checkpoint. An interrupted process may leave leases that expire or can be recovered through the existing coordination contract. Use a new state directory to restore or inspect a checkpoint without replacing existing state.

## Security and compatibility

The child receives a small, explicit environment. The fixture runs its own loopback listeners, uses synthetic bearer values, refuses redirects and external destinations, and retains its durable SQLite and atomic file checkpoint behavior. The trust boundary includes the operator-selected Node executable and the exact, reviewed fixture sources. On this host the full private network namespace is unavailable, so the loopback restriction comes from the pinned fixture and the development sandbox. Unreviewed or arbitrary code remains outside the allowed scope. The bridge uses the reviewed fixture without Node's experimental permission mode because it disables the fixture's required `fsync` on the supported runtime.

`HUB_MOCK_VERIFIED` records actual local coordination and synthetic MCP/A2A execution. Microsoft's separately pinned offline STDIO handshake tests a different surface. Live model-provider execution, enterprise connector authentication, consent and lifecycle operations require separate evidence and organization approval.

## Rollback

Revert the bridge commit on its isolated branch to withdraw the CLI, discovery entry, descriptor and tests. Remove only disposable run directories you no longer need, after preserving any required private evidence. The original fixture, current Hub control plane, shared governance, and other projects require no rollback.
