# F1 automatic mode (Claude Code)

This mode makes a Claude Code session apply F1 from the first message, with no
extra model call. It runs the same routing engine as the Codex hook
(`engineering_os.automatic_hooks`). It adds a small local skill shortlist and a
tool gate that the host enforces on subagents. The gate reads one tool map that
names both Claude Code's and Codex's tools, and its grant protocol is the same for
both engines.

يجعل جلسة Claude Code تطبّق F1 من أول رسالة بلا استدعاء نموذج إضافي. يستخدم محرّك
التوجيه نفسه الذي يستخدمه Codex، ويضيف قائمة مهارات قصيرة محلية، وبوابة أدوات يفرضها
المضيف على الوكلاء الفرعيين، بخريطة أدوات واحدة وبروتوكول منح واحد للمحرّكين.

## What it does

| Hook | Effect |
|---|---|
| `SessionStart` → `hook.py start` | Adds the shared start context (`engineering_os.automatic.START_CONTEXT`) plus a short Claude note: answer ordinary questions directly; for specialist work, claim the lease, grant, hand in, revoke, then review, one writer at a time; use Context7 only from the main session. |
| `UserPromptSubmit` → `hook.py prompt` | Owner commands get the shared engine's route context, unchanged. Other prompts get at most three `skills/<id>/SKILL.md` paths from a local lexical index of the catalog. A prompt must match at least two catalog terms that are not everyday words. Ordinary questions match nothing and get no output. |
| `PreToolUse` (`*`) → `hook.py tool` | Main session: no output, so the normal flow applies. `gaie-specialist`: reads are allowed; writes and patches only inside an active grant's paths; the shell only for an exact granted command; every other tool is refused. `gaie-verifier`: read tools only. A plugin's scoped name (`gaie:gaie-specialist`) and Codex's names (`gaie_specialist`, `gaie_verifier`) get the same role. Both may call `SubagentHandback` and `StructuredOutput`, which only return their report. Any subagent: Context7 tools are refused. |

The prompt hooks are advisory. Any error prints nothing, output never repeats the
prompt, and their commands end in `|| exit 0`, so a `hook.py` that cannot load never
blocks or erases a prompt.

## Failure mode

```text
python3 -I -B ".../hook.py" tool || python3 -I -B ".../fallback.py" || exit 2
```

Once `hook.py` has loaded it decides every call with exit 0 and refuses through a
JSON deny, never by exit code. A non-zero exit therefore means it could not load
(missing, a syntax error, a half-written edit), and the event is still unread on
stdin. `fallback.py`, under 40 lines of standard library, then refuses (exit 2) only an
event that names `"agent_id"`, so a broken `hook.py` never stops the main session and
never lets a subagent through. It also refuses an empty or unreadable stdin, which
means the event was consumed before the failure. Only if `fallback.py` cannot run
either is every call refused. Never edit `fallback.py` in a live session; edit
`hook.py` in a copy, check it with `python3 -I -B`, and move it in with an atomic
rename.

Inside `hook.py`, a subagent event it cannot read is refused. An empty event cannot be
told apart, so it is refused for every session. An event larger than 32 MiB is not
parsed: it is refused when it carries `"agent_id"` anywhere in its first 256 MiB, when
it is longer than that, or when the scan fails; a main-session event of 32 to 256 MiB
keeps the normal flow. A missing or malformed `tool-map.json` refuses every subagent
call and never touches the main session. The hook has a 10-second timeout; whether the
host also refuses a call when the hook times out is not verified.

## The shortlist

The shortlist reads `governance/policies/skill-fabric.json` and each listed `SKILL.md`
description on every prompt, so it always matches the checkout. Baseline skills and
the `gaie-*` engines are not listed; the router reaches them. Rows with `triggers`
(the on-demand rows of #72) are listed only when every trigger group matches, which
is the same rule as `engineering_os/on_demand.py`. Arabic prompts are widened with
the router's bilingual focus lexicon (`governance/policies/gaie-routes.json`) and a
short glossary in `hook.py`.

Words are matched by the router's own rule (`gaie_router._find`): a prompt word may
carry an attached prefix («لفيديوهات» reads as «فيديوهات»), a catalog word never loses
one. Everyday words («عربي», «متاحة», «منتج», «ترجمة», "arabic", "product") still rank
the skills a prompt reaches, but never count toward the two terms, so «ما أفضل منتج
عربي؟» gets nothing.

## One protocol for both engines

Claude Code and Codex follow the same steps. The coordination state is the private
`engineering_os.orchestration` store, outside Git (mode 0700). Every `hook.py`
command runs isolated, as `python3 -I -B`, so nothing on the checkout's import path is
loaded.

```bash
S=$HOME/.gaie-orchestration                  # private, outside Git
python3 -m engineering_os.orchestration --state-dir "$S" create --spec item.json --revision N \
  --actor lead --engine claude-code --role orchestrator
python3 -m engineering_os.orchestration --state-dir "$S" claim --task ITEM --version 1 \
  --actor dev-1 --engine codex --role development            # prints the lease id
python3 -I -B .claude/f1-automatic/hook.py grant --task ITEM --state-dir "$S" --lease LEASE \
  --path docs/x.md --path src/mod --command "python3 -m unittest tests.test_mod"   # prints sha256 and a receipt
# ... the gaie-specialist (Claude Code) or gaie_specialist (Codex) works the item ...
python3 -I -B .claude/f1-automatic/hook.py hand-in --expect SHA256   # exit 0 only for in-scope; prints a receipt
python3 -I -B .claude/f1-automatic/hook.py revoke --expect SHA256    # removes the grant
python3 -m engineering_os.orchestration --state-dir "$S" submit --task ITEM --version 2 \
  --actor dev-1 --engine codex --role development --lease LEASE --receipts receipts.json
# independent reviewers (testing, security, release) record their decisions with `review`
```

`grant` checks the store: the task must be active under that lease for at least
another minute, on the branch checked out here, and its paths must cover every
granted path. The grant records the lease and ends no later than it. `grant` and
`hand-in` print receipts (`{"kind": "f1-grant" | "f1-hand-in", "sha256": ...}`) for
`orchestration submit`. A gaie-verifier reviews only after revoke. `--no-lease`
grants without a lease, for local checks only.

One writer at a time. `grant` refuses while another grant is active, and it holds a
lock on `<git-dir>/gaie-f1/grant.lock` from that check to the rename of the new
grant, so two orchestrators cannot both pass it. Read-only verifiers may still run in
parallel. Writers that each need their own worktree are not supported yet: the gate
allows writes only inside this checkout, and `hand-in` checks only this checkout.

The grant is stored at `<git-dir>/gaie-f1/gs-grant.json`, outside the tracked tree.
`grant` writes it through a temporary file in that folder and an atomic rename, and
refuses a linked or non-directory `gaie-f1` folder, or anything but a regular file at
the grant path. Paths are literal repository paths; a directory covers what is below
it. A path may not be, hold or lie inside a gate file or `.claude/f1-automatic`, so
`.claude` itself cannot be granted; the gate treats a grant file that names one as no
grant. A command is plain words with no shell metacharacters or spaces inside a word,
and must match exactly. `grant` refuses more than 64 paths, more than 16 commands,
more than 32 words, or a lifetime outside 60 to 3600 seconds. The gate refuses the same
limits in a grant file, and a lifetime that is not positive, is longer than an hour,
ends more than an hour from now or after its lease; a `created_at` more than 60
seconds ahead of the clock is refused. The grant file is read only if it is a regular
file, not a link, of at most 256 KiB, in a plain folder.

`hand-in --expect` reports one status and exits 1 for every status but `in-scope`.
Every failing status but `no-grant` also removes the grant, so the specialist cannot
keep writing; grant again for a new attempt. After an `in-scope` hand-in, run
`revoke --expect SHA256`. It removes the grant; when the grant there has another
digest it removes that one too, reports `grant-changed` and exits 1. Without
`--expect`, it removes whatever grant is there. A directory left at the grant path is
removed when empty and never read as a grant.

| Status | Meaning |
|---|---|
| `grant-changed` | The grant file no longer has the digest `grant` printed: something rewrote it, so its paths and baseline are not trusted |
| `invalid-grant` | The grant file cannot be read as a grant |
| `git-changed` | The Git data hand-in compares against changed since the grant: the tree of the grant's commit, the repository config, or a `.gitignore` that changed or appeared |
| `gate-changed` | A gate file changed since the grant: `hook.py`, `settings.json`, `fallback.py` or `tool-map.json` in `.claude/f1-automatic`, `.claude/settings.json` or the git-ignored `.claude/settings.local.json` |
| `out-of-scope` | A tracked or untracked change since the grant lies outside the granted paths |
| `no-grant` | There is no grant to check |

`hand-in` does not trust Git state that a granted command can change. It hashes every
file of the grant's commit from the work tree itself, so index flags
(`assume-unchanged`, `skip-worktree`), staged files and clean filters cannot hide an
edit. A file whose size differs from the commit's (`ls-tree -l`) counts as changed
without being read, and a read stops as soon as a file grows past that size. A file
over 64 MiB is never read whole: its digest is a value that never compares equal, so
it always counts as changed, gate files included. Untracked files are listed against an
empty index with only the `.gitignore` files, never `.git/info/exclude` or
`core.excludesFile`. Objects are read with `--no-replace-objects`.

## Tool map

`tool-map.json` is the one scope policy for both engines. It names each tool by the
`tool_name` its host puts in a PreToolUse event, and gives it a class:

| Class | Claude Code | Codex | Specialist | Verifier |
|---|---|---|---|---|
| `read` | `Read`, `Grep`, `Glob` | none | allowed | allowed |
| `report` | `SubagentHandback`, `StructuredOutput` | none | allowed | allowed |
| `write` | `Write`, `Edit`, `MultiEdit` (`file_path`), `NotebookEdit` (`notebook_path`) | none | inside the grant | refused |
| `patch` | none | `apply_patch` (patch text in `command`) | every Add, Update, Delete and Move to path inside the grant | refused |
| `shell` | `Bash` | `Bash` (Codex's `exec_command`, `command`) | an exact granted command | refused |

A tool not in the map (`Agent`, `spawn_agent`, `WebFetch`, `update_plan`, `mcp__*`, ...)
is refused for both GAIE roles. Context7 is refused for every subagent by name, in
`hook.py` itself, whatever the map says.

## What hand-in proves, and what it does not

The tool gate is enforced by the host; it is not an OS sandbox. A granted command runs
with the user's rights. If it runs code the specialist wrote, such as a test or a build
script, that code can, before hand-in runs:

- rewrite `hook.py`, `fallback.py` or `tool-map.json`, including the code of
  `hand-in` itself;
- put a module on the import path, for example an ignored
  `engineering_os/__pycache__/*.pyc` that `python3 -B` still loads, since `-B` only
  stops writing bytecode, not reading it;
- change user or managed settings (`~/.claude/settings.json`, Codex's config) or the
  `python3` found on `PATH`;
- plant other git-ignored files.

hand-in then proves nothing about that item. Grant a command only when the specialist
cannot change what it executes. Without a granted command, the specialist's writes go
through the gate, and hand-in checks the state at the moment it runs; a process still
running afterwards can write again. Git-ignored files other than the gate files are
not checked.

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

Codex does not load this file. For Codex to use the same gate, its own hook
configuration would run the same `PreToolUse` command line; that file belongs to
Codex and is not changed here.

## Verify without a model

```bash
python3 -m unittest tests.test_f1_claude_automatic
python3 -I -B .claude/f1-automatic/hook.py shortlist "Add a security review of the dependency supply chain"
```

`docs/evidence/f1-claude-activation.json` records the native check. The real Claude
Code CLI ran with `--settings .claude/f1-automatic/settings.json` in
`bypassPermissions` mode against a scripted local stand-in for the model API, with no
model and no network. The record covers what the host did: which hooks it ran, which
calls it refused, a grant bound to an orchestration lease, the main session and a
specialist with `hook.py` broken, the latency, and the context size.
