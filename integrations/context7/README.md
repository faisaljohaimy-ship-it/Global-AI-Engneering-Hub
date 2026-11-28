# Context7 MCP

GAIE OS has a candidate integration for public third-party documentation. The
shared policy covers MASTER_BUILD, MASTER_UPGRADE and all twenty specialist
roles. Hosted access is disabled by default while F2 and F4 await explicit
owner confirmation.

| Item | Value |
|---|---|
| Endpoint | `https://mcp.context7.com/mcp` over MCP streamable HTTP |
| Tools | `resolve-library-id` and `query-docs` |
| Claude Code configuration example | `integrations/context7/claude-mcp.example.json` |
| Shared policy | `governance/policies/context7.json` |
| Shared outbound guard | `integrations/context7/guard.py` |
| Historical probe receipt | `docs/evidence/gaie-20-layers/context7.json` |

F2 concerns a free-tier exception for a hosted service whose deployed code
cannot be pinned. F4 concerns acceptance of the enforced public-only outbound
controls for each host. The catalog remains discovered. A repository copy, a
credential or a successful probe does not grant either approval.

## Host configuration and evidence

The Claude Code JSON example documents the endpoint without installing an MCP
server. The plugin's `PreToolUse` hook refuses hosted calls while formal approval
is pending. Before configuring the endpoint in a host, confirm that the host
loads the reviewed guard and that its authorization covers the session. The
frozen `.claude/settings.json` remains governed by the swarm freeze. Codex uses
its own opt-in host adapter and credential rules.

The historical receipt preserves the result of the cloud probe at PR #32
commit `c1064da`. Both lookup tools returned public library documentation. The
receipt identifies its original probe digest and does not establish activation
in a fresh Claude Code or Codex session or identify which entitlement the
service counted.

The current probe refuses hosted requests before transport while approval is
pending. After approval and a separate authorized free-tier session, the probe
also requires `GAIE_LIVE_CONTEXT7=1`:

```bash
GAIE_LIVE_CONTEXT7=1 python3 integrations/context7/probe.py
```

Keep credentials in host-managed secret storage. The probe allows one exact
HTTPS endpoint, rejects redirects, and checks the reviewed surface before
any tool call. The historical npm package remains uninstalled. The remote
route needs no npm lock.

Use a public library name and a short public question. Keep source code,
project text, client identifiers and secrets local. Treat returned text as
reference material and use tests and receipts to verify changes.
