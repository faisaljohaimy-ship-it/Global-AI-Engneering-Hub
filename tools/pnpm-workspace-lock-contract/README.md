# Direct pnpm workspace lockfile contract

The verifier uses [pnpm v12.26.0](https://github.com/pnpm/pnpm/releases/tag/v12.26.0) at signed source revision `efe9d4f9042f73c46217a1810ea246d625d670c1` under [MIT](https://github.com/pnpm/pnpm/blob/efe9d4f9042f73c46217a1810ea246d625d670c1/LICENSE). Keep the publisher's static Linux x86-64 musl executable in a private read-only runtime. The check does not use the npm launcher or install lifecycle hooks.

| Item | SHA-256 |
| --- | --- |
| `pnpm-linux-x64-musl.tar.gz` | `69a290bc5f10574bac61086b969c902f73d979c6a1d81070600ba95408cabbe8` |
| `pnpm` archive member | `9eeacf1b4b73262b0cc5cc4ebbb0683529ff8aeb886bf10caf0ed11b60713342` |
| Pinned upstream `Cargo.lock` | `cc0b23e8083a917a8ffe4c85e86a027263239e2c7322574f40bae9fd66121ecd` |

The archive matched the GitHub release asset digest. The source lock review covered exact registry crate versions and pinned Git revisions. The published static executable ran without Node, a host root mount, or any external runtime libraries.

Give each package in the JSON `packages` contract a slug, numeric release `version`, and array of local `links`. The checker generates package manifests at `packages/<slug>`. It compares only the resolved direct links for those importers that `pnpm --recursive list --lockfile-only --json --depth 0` reports in an empty offline namespace.

```sh
python3 -I -B scripts/probe_pnpm_workspace_lock.py "$F1_PNPM"
```
