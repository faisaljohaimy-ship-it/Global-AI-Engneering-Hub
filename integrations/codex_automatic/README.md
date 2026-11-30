# Native Codex adapters

This package contains local adapters for the official Codex SDK and the Codex App Server stdio protocol. The npm lock pins the SDK, CLI and target binaries, including their registry integrity hashes. The lock and local version checks use `0.172.0` for both packages. Install the packaged runtime independently from any globally installed `codex` command.

```sh
cd integrations/codex_automatic
npm ci --ignore-scripts --no-audit --no-fund
npm run probe
npm test
```

`probeAppServer()` sends `initialize`, `initialized` and `thread/start` to the pinned binary in a private temporary profile. It validates the ephemeral read-only thread, disabled shell networking, and loopback-only probe provider. `inspectSdk()` checks the installed SDK and runtime version, constructs an SDK thread, and checks the thread methods. Both probes report zero model turns. Their isolated profiles receive a fixed environment without inherited sign-in state or credentials and are removed when the probes finish.

## Runtime entry points

`runWithSdk(options)` and `runWithAppServer(options)` each run one bounded text turn after the deployment opts in. Their options are `authorization`, `workingDirectory`, `model`, `prompt`, and optional `timeoutMs` and `signal`. The application must deliver the `authorization` object from its trusted approval layer. It contains `approved: true`, a nonempty `reference`, the approved `model`, and the approved canonical `workingDirectory`. An approval reference records the caller's assertion and must be validated by the deployment before use.

Live execution requires all of the following.

- Approval for OpenAI model access, prompt and file disclosure, the project and model, and the applicable usage budget.
- A dedicated process environment with `GAIE_CODEX_LIVE=1` and the approved project credential in `GAIE_CODEX_OPENAI_API_KEY`, supplied by the deployment's secret manager. Stage only approved inputs in the exact authorized directory. Its ancestors must be free of project Codex and MCP configuration.
- A deployment-level filesystem and credential isolation boundary. Codex's read-only setting constrains writes. The deployment must separately limit accessible files and restrict outbound provider traffic to its approved OpenAI route. The adapters use `https://api.openai.com/v1`.

Both adapters use read-only native settings, disable web search, and use approval policy `never` so they cannot grant an escalation. The App Server adapter stops on unexpected server approval or client requests. Neither probe submits a turn or changes the user's shared Codex configuration.

The SDK and App Server smoke tests establish native local compatibility. A live model turn requires separate deployment authorization and was outside the smoke checks. See the [Codex SDK](https://developers.openai.com/codex/sdk/), [App Server protocol](https://developers.openai.com/codex/app-server/) and [pinned Codex source release](https://github.com/openai/codex/tree/rust-v0.172.0).
