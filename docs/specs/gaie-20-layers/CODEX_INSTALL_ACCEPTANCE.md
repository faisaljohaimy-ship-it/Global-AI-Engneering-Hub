# Codex integration handoff for PR #31

Base for the handoff is the final-integration branch. Keep its existing
twenty-layer registry, security controls, role policy and MASTER prompt pins.
The Codex branch adds an installation layout, a disabled Context7 profile and
cross-layout acceptance. The existing release and cinema lanes retain their
source ownership.

The upstream [ownership handoff](CODEX_HANDOFF.md) also identifies the native
Codex agent adapters and the shared Context7 work in PR #32.

## Install and verify

A clone of the Hub has six Codex skills in `.agents/skills`. These are small
entry points to the canonical skill and policy sources. For a separate project
or user installation, the bootstrap supplies the required public runtime files
and pinned policy bytes locally. It lists planned changes by default, preserves
foreign or modified files and verifies the resulting bytes before use.

```sh
python3 scripts/gaie_codex_bootstrap.py check
python3 scripts/gaie_codex_portable.py install --scope project --target /path/to/project
python3 scripts/gaie_codex_portable.py install --scope project --target /path/to/project --apply
python3 scripts/gaie_codex_portable.py verify --scope project --target /path/to/project
python3 scripts/gaie_codex_portable.py uninstall --scope project --target /path/to/project
```

Portable installation uses POSIX directory descriptors and file locking. User
installation uses `--scope user`. Review an update before applying it.
Use an operator-owned, reviewed target with no group or other write access.
Use the same trusted hub checkout to resume an interrupted apply. Keep the
temporary installation recovery record in place until the next apply reconciles
it. If a simultaneous edit prevents automatic recovery, the installer keeps
the current file and reports the hidden backup path. Review both files before
clearing the collision and applying again. Only use bookkeeping records created
by your trusted installation.
Whenever a canonical skill or pinned policy changes, use the Hub check and
render commands to review and refresh its projections, then run the parity checks. Read and validate
the existing MASTER pin before using it. Routes describe intent and target.
All write operations still need separately approved, isolated execution.

### Native agent definitions

Install the two native roles independently of the skills. For a project, the
installer uses `<target>/.codex/agents`. For a user profile, use `--scope user`
and omit `--target`. The destination is `$CODEX_HOME/agents` when
`CODEX_HOME` is set and `~/.codex/agents` otherwise.

```sh
python3 scripts/gaie_codex_portable.py install --component native-agents --scope project --target /path/to/project
python3 scripts/gaie_codex_portable.py install --component native-agents --scope project --target /path/to/project --apply
python3 scripts/gaie_codex_portable.py verify --component native-agents --scope project --target /path/to/project
python3 scripts/gaie_codex_portable.py uninstall --component native-agents --scope project --target /path/to/project --apply
```

Trust the reviewed project through Codex before testing project discovery.
Supply the approved Hub checkout when assigning either role so it can read its
shared contract. Establish the verifier's read-only host boundary before giving
it access to a work item. The role files disable specific native features and
inherit filesystem, approval, network and MCP controls from the invoking host.

## Acceptance checks and their scope

| Item | Check | Evidence boundary |
| --- | --- | --- |
| I | A fresh Codex thread loads the standalone project's existing `AGENTS.md` and discovers the six installed skills. The native role roster exposes both installed definitions. Install and uninstall preserve the project instructions byte for byte. | Trusted standalone project and native discovery without model calls. |
| J | Standalone route calls from both installed layouts agree in Arabic and English, preserve audit-only grants and leave ambiguous repositories unresolved. Write-branch suggestions use the calling engine's own namespace. | CLI policy behavior. |
| K | Both layouts contain the same pinned MASTER documents. The Codex loader and generated Hub skill verifier enforce the pin and detect copy drift. | Installed text and verification, separate from model behavior. |
| L | Both layouts resolve build and upgrade through the existing twenty-role policy. Fresh Codex sessions expose the two installed native roles in project and user scopes. | Team and native role discovery. Staffing is measured in the executing session. |
| M | A native Codex client lists and calls the two permitted tools on a loopback fixture using a synthetic bearer. | Streamable HTTP and tool filtering. The hosted profile stays disabled. |
| N | The portable Codex layout copies the central motion policy. The existing validator requires every current motion to have a defined classification. | Shared policy, with runtime rendering evidenced separately. |
| O | Fresh CLI processes restore checkpoints into separate stores in both directions and accept each handover under the new engine label. | Private state integrity and recovery, separate from interactive host-to-host model transfer. |

```sh
python3 -m unittest discover -s tests/codex -v
GAIE_CHECK_CODEX_CONTEXT7=1 python3 -m unittest tests.codex.test_codex_context7
```

The native Context7 proof uses a local fixture and needs a local Codex binary
and loopback sockets. See [Context7 profile](../../../integrations/context7-codex/README.md).
Use the existing full-tier GitHub isolation check on the exact integration
tree before release. The integration release gate now requires that job. Verify the
final combined SHA before publishing.
