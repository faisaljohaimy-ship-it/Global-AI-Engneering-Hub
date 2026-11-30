---
name: gaie-universal
description: Route natural-language requests to build, upgrade, speed up, audit, fix, create motion for, or release a project using a reviewed GAIE hub checkout. Invoke for matching owner requests in English or Arabic.
---

Use the reviewed GAIE hub checkout available to the current host. Resolve it from
the active repository or an explicitly configured hub location. If a hub cannot
be verified, report the missing checkout and preserve the current project.

1. From the hub root, run `python3 -B scripts/gaie_codex_bootstrap.py check`.
   Stop GAIE routing if any projection fails verification.
2. Route the exact owner request as a single argument from the same checkout with
   `python3 -B -m scripts.gaie_codex_route -- "<request>"`. Use the router's
   `--workspace` option only for an already selected workspace.
3. Read the routed skill and the applicable repository instructions. If the
   router reports ambiguity, ask which project the owner meant. If a required
   capability or grant is unavailable, report the blocker.
4. For build and upgrade, apply the existing team policy and independent review
   requirements. Use capabilities only within their verified host, target and
   authorization.
5. Report observed execution and verification results. Keep hub installations,
   project writes, provider actions and releases within their own approval gates.

The skill can be loaded by an Agent Plugins host that supports skill discovery.
Its shell commands also require the GAIE checkout and a permitted local runtime.
