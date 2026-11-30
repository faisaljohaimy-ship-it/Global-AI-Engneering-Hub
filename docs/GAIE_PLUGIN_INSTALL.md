# GAIE Universal Agent Plugin

The native Codex package lives in `plugins/gaie-universal/`. The repository
marketplace is `gaie-codex`, the plugin ID is `gaie-universal@gaie-codex`, and
Codex discovers the skill as `gaie-universal:gaie-universal`. The package carries
workflow instructions for a reviewed GAIE Hub checkout. It declares no remote
MCP server and needs no service credentials to install. This package uses the
Codex compatibility manifest so the reviewed CLI can discover its event
handlers. A separate [hook-free ChatGPT distribution candidate](GAIE_CHATGPT_PLUGIN.md)
uses the portable Agent Plugins format. [OpenAI plugin format](https://developers.openai.com/plugins/build/plugins)

## Pin and install locally

Use a checkout at a reviewed, immutable commit. Keep that checkout at its pinned
revision while it is registered as a marketplace, since a local marketplace
continues to reference its source directory. The current plugin package version is
`1.0.0`. Install into the operator's intended Codex profile.

```sh
gaie_hub=/absolute/path/to/reviewed-gaie-checkout
gaie_revision=REPLACE_WITH_REVIEWED_FULL_COMMIT_SHA
(
  set -eu
  test "$(git -C "$gaie_hub" rev-parse HEAD)" = "$gaie_revision"
  test -z "$(git -C "$gaie_hub" status --porcelain --untracked-files=all -- \
    plugins/gaie-universal .agents/plugins scripts/install_gaie_plugin.py)"
  codex plugin marketplace add "$gaie_hub"
  codex plugin add gaie-universal@gaie-codex
  codex plugin list --marketplace gaie-codex --json
)
```

Confirm the returned installed version, enabled state and local source against
your review. For the hook-enabled package, set
`GAIE_AUTOMATIC_HUB_ROOT` to the reviewed hub root and
`GAIE_AUTOMATIC_HUB_REVISION` to its reviewed full commit before launching
Codex. Review the hook in Codex's trust interface. The hook is a local host
capability, and untrusted or managed-disabled hooks stay inactive. [OpenAI hook trust](https://developers.openai.com/codex/hooks)

Use the existing private project registry to enroll an authorized checkout once.
The auto-router matches the current Git origin to a unique registration before
it performs a local inventory. Set `GAIE_HOME` to a private directory outside
Git when using a dedicated profile. Set `GAIE_AUTOMATIC_RECORD=1` to retain
inventory evidence and recover expired receipt leases in that project scope.
The [activation contract](specs/operating-system/automatic-activation.md)
describes operational boundaries.

## Optional AGENTS.md instructions

Use one or both scopes where you have authority to make the change, from the
same reviewed package checkout. The global scope uses your current Codex home,
with `--target` available for a different profile. Repo scope requires the
absolute root of an existing Git checkout and refuses changes to the Hub's
protected root instructions.

```sh
python3 -B "$gaie_hub/scripts/install_gaie_plugin.py" install --scope global \
  --version 1.0.0
python3 -B "$gaie_hub/scripts/install_gaie_plugin.py" install --scope repo \
  --target /absolute/path/to/project --version 1.0.0
```

Both commands preview the change. Repeat the chosen command with `--apply` to
append one versioned block. Repeating an applied install leaves the block intact.
Use the `status` command and the same scope and target to check what is present.
Existing file contents and ordinary permission bits are preserved. The
installer refuses linked files, changed managed text and a different installed
version. Coordinate with anyone editing the same file during installation.
Host precedence, including `AGENTS.override.md` and instruction size limits,
still applies. Start a new Codex session to exercise instruction discovery.
[Codex AGENTS.md discovery](https://developers.openai.com/codex/guides/agents-md)

## Roll back

Use the exact package version that installed the block. Run `rollback` with the
original scope, target and `--version 1.0.0`. Add `--apply` to remove only the
managed block. The installer restores a previously absent file to absence if no
other content was added. Keep a reviewed checkout of a prior release to
reinstall that release after rollback.

Remove the native installation using the same Codex profile.

```sh
codex plugin remove gaie-universal@gaie-codex
codex plugin marketplace remove gaie-codex
```

Remove the marketplace only if no other installation needs that source.

## Host support

- **Codex CLI.** Local marketplace registration, plugin installation, and
  enabled skill discovery were verified with the installed
  `0.172.0-alpha.2` CLI in a disposable profile. This discovery made no model
  calls. The CLI also delivered both lifecycle events after profile-scoped
  hook trust. The test used a local synthetic responses endpoint.
- **Codex in ChatGPT desktop.** OpenAI documents repo and personal local
  marketplaces for supported desktop clients. Use the marketplace and host
  hook review there. Native desktop behavior needs its own verification.
  [OpenAI local marketplaces](https://developers.openai.com/plugins/build/plugins)
- **Hosted ChatGPT and public distribution.** Local AGENTS files and Codex hook
  scripts require a local execution surface. OpenAI's public submission flow
  currently excludes packages with lifecycle hooks. Workspace publication and
  any hosted MCP connection require separate supported surfaces and
  authorization. [OpenAI submission limits](https://developers.openai.com/plugins/deploy/submission)
