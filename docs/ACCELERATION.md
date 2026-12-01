# Acceleration and recovery

The operating objective is **minimum time to an accepted, verified result**.
Correctness, privacy, existing permissions and the user's budget remain constraints.
First-token speed and tokens per second are useful measurements, but do not alone
identify the best coding or engineering system.

## Inspect the tools that this host actually exposes

```sh
python3 hub.py toolchain
python3 hub.py toolchain --capability coding
python3 hub.py toolchain --capability model-access
python3 hub.py openrouter status
```

`integrations/ACCELERATION.json` maps 37 options to 15 capabilities. The command
only inspects PATH and installed Python package metadata. It does not execute a
candidate, import its code, install a package, contact a provider, reveal local
paths or automatically switch engines. A remote service or workflow requires its
own host check. Project-local Node packages and remote n8n instances may exist even
when a matching global binary is absent.

| Capability | First option to assess | Alternatives to assess |
| --- | --- | --- |
| Coding engine | Existing Codex host | Claude Code, OpenCode, Aider, Goose, Hermes |
| Model access | Existing OpenRouter binding | Approved LiteLLM route or Groq endpoint |
| Local inference | Ollama | llama.cpp, vLLM, SGLang |
| Public documentation | Versioned official documentation | Verified DevDocs cache |
| Reusable workflows | Agent Skills format | Reviewed Superpowers workflows |
| Agent integration | Existing MCP adapter | ACP when the target client contract requires it |
| Browser work | Existing Playwright setup | Stagehand when its task contract and cost are appropriate |
| Python environment | uv | pip with the same reviewed lock |
| Python linting | Ruff | Existing project checks remain mandatory |
| JavaScript packages | Existing pnpm lock | Reviewed npm/Bun migration when justified |
| Build cache | Existing Nx project | Turborepo after compatibility and cache-invalidation review |
| Orchestration | Existing LangGraph implementation | Temporal or n8n through a project-specific adapter |
| Context preparation | Reviewed Headroom boundary | Scoped reads and private checkpoints |
| Model evaluation | promptfoo | Existing project acceptance suite |
| Media | FFmpeg for supported editing operations | Blender for supported render operations |

These are conditional options, not interchangeable packages or approved executable
fallbacks. The capability's `condition` governs suitability. Prefer an already
working integration. Choose one primary and one verified alternate per actual task;
do not install competing frameworks merely because they appear in the inventory.

The discovery manifest contains official source URLs but does not claim a current
release is reviewed. Before importing any new external tool, pin an immutable
revision, inspect its license/security/dependencies, and record its permitted data
and cost scope in the existing capability process. Existing approval scopes remain
authoritative; an installed version can differ from the approved version.

## Governing execution prompt

Use this contract as project-level instructions in an authorized host, subject to
that host's platform rules and the user's current scope. The personal
`gaie-resilient-execution` skill carries the same workflow for supported skill
surfaces. A file existing here does not prove another host loaded it.

> Resume the verified project, specification, branch and checkpoint. Complete the
> authorized task and keep the user informed of meaningful results. Use the
> existing modular architecture and measured evidence to choose the fastest
> suitable implementation. Parallelize independent work within actual host limits;
> keep one writer per branch and path. Reuse existing authorized connections.
> Separate discovery, installation, authentication, successful execution and
> project verification. Keep credentials and private payloads out of public files.
> Apply the same target, quality, privacy, permission, quota and budget constraints
> to every primary and alternate. Bound retries and wall time. Stop an affected
> route on authentication, authorization, ownership, budget or moderation denial.
> Resolve uncertain outcomes before replaying writes or generation requests.
> Preserve required gates and use independent review. Record exact revisions,
> focused tests and actual live evidence. Close a task when its acceptance is met;
> preserve unresolved blockers and the next executable step. Never claim unlimited
> operation, zero possible errors, a faster model without measurement, or native
> activation in a host that was not verified.

## Prove improvement

Use equivalent tasks and record accepted-task rate, regressions, p50/p95 elapsed
time, first-token latency where relevant, retries, peak resources and actual cost.
Keep the quality threshold fixed. Test cache invalidation and recovery from stale
heads, expired leases, duplicate writers, timeout, rate limits and denied access.
Use the existing project checks; do not run unrelated full suites repeatedly.

For gateway execution and existing n8n credentials, see
[OpenRouter](OPENROUTER.md) and [n8n verification](N8N_OPENROUTER.md).
