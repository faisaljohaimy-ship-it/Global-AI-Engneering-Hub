# F1 automatic mode (Claude Code)

This mode makes a Claude Code session apply F1 from the first message, with no
extra model call. It runs the same routing engine as the Codex hook
(`engineering_os.automatic_hooks`). It adds a small local skill shortlist and a
tool gate that the host enforces on subagents.

يجعل جلسة Claude Code تطبّق F1 من أول رسالة بلا استدعاء نموذج إضافي. يستخدم محرّك
التوجيه نفسه الذي يستخدمه Codex، ويضيف قائمة مهارات قصيرة محلية، وبوابة أدوات يفرضها
المضيف على الوكلاء الفرعيين.

## What it does

| Hook | Effect |
|---|---|
| `SessionStart` → `hook.py start` | Adds the shared start context (`engineering_os.automatic.START_CONTEXT`) plus a short Claude note: answer ordinary questions directly, grant, hand in and revoke specialist work one writer at a time, and use Context7 only from the main session. About 900 bytes (893 in the recorded check). |
| `UserPromptSubmit` → `hook.py prompt` | Owner commands get the shared engine's route context, unchanged. Other prompts get at most three `skills/<id>/SKILL.md` paths from a local lexical index of the catalog. A prompt must match at least two catalog terms. Ordinary questions match nothing and get no output. |
| `PreToolUse` (`*`) → `hook.py tool` | Main session: no output, so the normal flow applies. `gaie-specialist`: reads are allowed; writes only inside an active grant's paths; Bash only for an exact granted command; every other tool is refused. `gaie-verifier`: Read, Grep and Glob only. A plugin's scoped name, such as `gaie:gaie-specialist`, gets the same role. Both may call `SubagentHandback` and `StructuredOutput`, which only return their report. Any subagent: Context7 tools are refused. |

The prompt hooks are advisory. Any error prints nothing, and output never repeats the
prompt. The tool gate fails closed for subagents: its command ends in `|| exit 2`,
and a subagent event it cannot read is refused. An empty event cannot be told apart,
so it is refused for every session. An event larger than 32 MiB is not parsed: it is
refused when it carries `"agent_id"` anywhere in its first 256 MiB, when it is longer
than that, or when the scan fails; a main-session event of 32 to 256 MiB keeps the
normal flow. Because of `|| exit 2`, a missing or broken `hook.py` blocks every tool
call, the main session's included: replace it only by an atomic rename of a checked copy.
The hook has a 10-second timeout; whether the host also refuses a call when the hook
times out is not verified.

The shortlist reads `governance/policies/skill-fabric.json` and each listed `SKILL.md`
description on every prompt, so it always matches the checkout. Baseline skills and
the `gaie-*` engines are not listed; the router reaches them. Rows with `triggers`
(the on-demand rows of #72) are listed only when every trigger group matches, which
is the same rule as `engineering_os/on_demand.py`. Arabic prompts are widened with
the router's bilingual focus lexicon (`governance/policies/gaie-routes.json`) and a
short glossary in `hook.py`.

## Specialist grant

The orchestrator, in the main session, grants one work item before `gaie-specialist`
starts, and checks the result before `gaie-verifier` reviews it:

```bash
python3 .claude/f1-automatic/hook.py grant --task ITEM --path docs/x.md --path src/mod \
  --command "python3 -m unittest tests.test_mod" --ttl 3600     # prints the grant's sha256
python3 .claude/f1-automatic/hook.py hand-in --expect SHA256    # exit 0 only for in-scope
python3 .claude/f1-automatic/hook.py revoke --expect SHA256  # removes only that grant
```

One writer at a time. `grant` refuses while another grant is active, so a running
specialist never finds another item's paths in place of its own. Read-only
`gaie-verifier` agents may still run in parallel. Writers that each need their own
worktree are not supported yet: the gate allows writes only inside this checkout, and
`hand-in` checks only this checkout.

The grant is stored at `<git-dir>/gaie-f1/gs-grant.json`, outside the tracked tree.
Paths are literal repository paths; a directory covers what is below it. A command
is plain words with no shell metacharacters or spaces inside a word, and must match
exactly. `grant` refuses more than 64 paths, more than 16 commands, more than 32
words, or a lifetime outside 60 to 3600 seconds. The gate refuses the same limits in a
grant file, and a lifetime that is not positive, is longer than an hour, or ends more
than an hour from now; a `created_at` more than 60 seconds ahead of the clock is refused.
The grant file is read only if it is a regular file, not a link, of at most 256 KiB.

`hand-in --expect` reports one status and exits 1 for every status but `in-scope`.
Every failing status but `no-grant` also removes the grant, so the specialist cannot
keep writing; grant again for a new attempt. After an `in-scope` hand-in, run
`revoke --expect SHA256` once the item is done. With `--expect`, `revoke` exits 1 and
keeps a grant whose digest differs; without it, it removes whatever grant is there.

| Status | Meaning |
|---|---|
| `grant-changed` | The grant file no longer has the digest `grant` printed: something rewrote it, so its paths and baseline are not trusted |
| `invalid-grant` | The grant file cannot be read as a grant |
| `git-changed` | The Git data hand-in compares against changed since the grant: the tree of the grant's commit, or the repository config |
| `gate-changed` | One of the checkout's gate files changed since the grant: `.claude/f1-automatic/hook.py`, `.claude/f1-automatic/settings.json`, `.claude/settings.json` or the git-ignored `.claude/settings.local.json` |
| `out-of-scope` | A tracked or untracked change since the grant lies outside the granted paths |
| `no-grant` | There is no grant to check |

`hand-in` does not trust Git state that a granted command can change. It hashes every
file of the grant's commit from the work tree itself, so index flags
(`assume-unchanged`, `skip-worktree`), staged files and clean filters cannot hide an
edit. It lists untracked files against an empty index with only the `.gitignore`
files, never `.git/info/exclude` or `core.excludesFile`, and reports every `.gitignore`
that is not in the commit, even one that ignores itself. It reads objects with
`--no-replace-objects`, and it refuses when the commit's tree listing or the repository
config changed since the grant.

This is a host-enforced tool gate, not an OS sandbox. A granted command can still
write wherever its process may, the grant file included: the gate reads the grant on
every call, so a rewritten grant widens the specialist's writes until `hand-in`
catches it. `hand-in` checks the state at the moment it runs; a process still running
afterwards can write again. Git-ignored files other than the gate files are not
checked. The gate files are only the checkout's own: user settings
(`~/.claude/settings.json`), managed settings and the `python3` found on `PATH` also
decide what runs, and hand-in does not check them.

## Use

Local CLI, one session:

```bash
claude --settings .claude/f1-automatic/settings.json
```

A cloud session cannot pass `--settings`, and `.claude/settings.json` is frozen
(`swarm/phase3/FREEZE.json`). A configured environment can install this mode with a
setup script. The script refuses to replace an existing local settings file, so it
cannot share an environment with route-only mode:

```bash
if [ -d Global-AI-Engneering-Hub ]; then (cd Global-AI-Engneering-Hub && test ! -e .claude/settings.local.json \
  && cp .claude/f1-automatic/settings.json .claude/settings.local.json \
  && echo .claude/settings.local.json >> .git/info/exclude); fi
```

That environment needs the owner's approval. Before relying on the mode, open a new
session in it and ask an ordinary question, then send one Arabic and one English
engineering request.

## Verify without a model

```bash
python3 -m unittest tests.test_f1_claude_automatic
python3 .claude/f1-automatic/hook.py shortlist "Add a security review of the dependency supply chain"
```

`docs/evidence/f1-claude-activation.json` records the native check. The real Claude
Code CLI ran with `--settings .claude/f1-automatic/settings.json` in
`bypassPermissions` mode against a scripted local stand-in for the model API, with no
model and no network. The record covers what the host did: which hooks it ran, which
calls it refused, the latency, and the context size.
