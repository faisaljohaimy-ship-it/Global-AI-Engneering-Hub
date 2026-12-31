# Offline NATS subject delivery

The checker compares explicit delivery expectations with an actual NATS server on one private loopback connection. The worker checks that `lo` is the sole interface and verifies the server version and local listener in its greeting. A `PING`/`PONG` barrier follows each publication, so an excluded publication is observed through protocol ordering without using idle socket timeouts as evidence.

Prepare the [NATS Server 2.15.3 Linux x86-64 archive](https://github.com/nats-io/nats-server/releases/download/v2.15.3/nats-server-v2.15.3-linux-amd64.tar.gz) with SHA-256 `32e18c1e78d7ef4f86e483070eef3abb2647c3d4d67e29668077c7ad81da0797`. The same digest appears in the public GitHub release metadata and the publisher's [SHA256SUMS](https://github.com/nats-io/nats-server/releases/download/v2.15.3/SHA256SUMS). The annotated `v2.15.3` source tag passes GitHub's signature verification and points to `2a9066eb57ff4aa50d8e6a979bdfbd6a8b9db251`, which matches the executable's Go build information. Extract the statically linked `nats-server` into a private runtime directory. Its expected SHA-256 is `c1a56aca1f0210120dd816a345a7da7561ad0adee9bcac59e1be5d7d111031f2`. The upstream release is Apache-2.0.

```json
{
  "subscription": "fixture.orders.*",
  "cases": [
    {"subject": "fixture.orders.created", "delivered": true},
    {"subject": "fixture.orders.created.extra", "delivered": false}
  ]
}
```

```sh
python3 -I -S -B tools/nats-subject-delivery/check.py --workspace WORKSPACE --runtime RUNTIME fixture.json
python3 -I -S -B scripts/probe_nats_subject_delivery.py RUNTIME
```

The adapter verifies the executable and the reviewed Debian CPython runtime, stages one read-only JSON fixture up to 4 KiB, and starts a fresh kernel network namespace. The server listens on `127.0.0.1` with one ephemeral port. The test uses generated payloads, read-only source/runtime mounts and a writable temporary memory filesystem. It shuts down the child server after every verdict. Scope is core NATS with a single fixed loopback connection and one subscription.
