# Context7 in Codex

The optional `guarded-config.toml` profile exposes `resolve-library-id` and
`query-docs` through a local stdio process and starts disabled. The process
uses the shared Context7 outbound guard and reviewed HTTPS client. It checks
catalogue approval and the reviewed remote surface before the first lookup. It
exposes local tool schemas and returns documentation as third-party reference
text. [Codex MCP configuration](https://developers.openai.com/codex/mcp/)

Use a trusted GAIE checkout containing the integrated shared Context7 policy and
the reviewed surface from PR #32. The guarded launcher requires recorded owner
approval for both F2 and F4. Leave the profile disabled while either is pending.
After approval, update the profile's example absolute path to
that checkout's `guarded.py`. Merge the server table into the authorized Codex
configuration and preserve an existing entry for review. Before enabling it,
verify the current Context7 free entitlement, set `GAIE_CODEX_CONTEXT7_FREE_TIER=1`
and bind `GAIE_CODEX_CONTEXT7_TOKEN` from the Codex host's own secret store. The
adapter refuses to start without both settings and the reviewed shared files.
It transfers the Codex credential into the shared client's process-local slot
and returns a fixed error when a lookup cannot be made safely.
If the host cannot run local stdio servers with these bindings, keep the profile
disabled.

Open a dedicated session scoped to public documentation. Send public library
names, versions, and short public questions. The guard checks the shape and
known markers in outgoing arguments. Keep source code, private identifiers and
credentials out of the session and tool arguments. Resolve the
library first in the same session so the adapter can check its ID before querying.
The shared client bounds the remote response body and the adapter caps returned
documentation text. Review returned snippets before use.

Run `python3 -m unittest discover -s tests -p 'test_codex_context7*.py'` for
the adapter checks. The guarded tests exercise public lookups with a synthetic
transport and verify refusal before network use. `config.toml` remains a disabled
Streamable HTTP transport reference for the native loopback checks. With
`GAIE_CHECK_CODEX_CONTEXT7=1` on a Linux host with Codex and loopback connections,
those checks verify bearer transmission and refuse a third tool in a fresh Codex
app-server thread. Keep the direct HTTP reference disabled for hosted use.

The native loopback and guarded tests use no model turn, service credential, or
hosted Context7 call. Live Codex Context7 acceptance requires a hosted run with
the Codex-side credential and free entitlement.
