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
| `UserPromptSubmit` → `hook.py prompt` | Owner commands get the shared engine's route context, unchanged. Other prompts get at most three `skills/<id>/SKILL.md` paths from a local lexical index of the catalog. A prompt must match at least two catalog terms that are not everyday words. Most ordinary questions match nothing and get no output; one that happens to use two catalog words ("What is the history of navigation?") can still get the note, which tells the model to ignore it when no skill fits. |
| `PreToolUse` (`*`) → `hook.py tool` | Main session: `{}`, no decision, so the normal flow applies. `gaie-specialist`: reads are allowed; writes and patches only inside an active grant's paths; the shell only for an exact granted command; every other tool is refused. `gaie-verifier`: read tools only. A plugin's scoped name (`gaie:gaie-specialist`) and Codex's names (`gaie_specialist`, `gaie_verifier`) get the same role. Both may call `SubagentHandback` and `StructuredOutput`, which only return their report. Any subagent: Context7 tools are refused. |

The prompt hooks are advisory. Any error prints nothing, output never repeats the
prompt, and their commands end in `|| exit 0`, so a `hook.py` that cannot load never
blocks or erases a prompt.

## Failure mode

```sh
o=$(python3 -I -B ".../hook.py" tool) && case $o in '{'*) printf '%s\n' "$o"; exit 0;; esac
r=$(python3 -I -B ".../fallback.py") && [ "$r" = main-session ] && exit 0
echo 'F1: the tool gate could not decide; the call is refused.' >&2; exit 2
```

(one line in `settings.json`). Once `hook.py` has loaded it prints one JSON object for
every call, `{}` or a deny, and exits 0. The command passes that object on only when
`hook.py` exited 0 and the output starts with `{`. Anything else means `hook.py` did not
run to the end: it is missing, has a syntax error, or was cut short. A file emptied
between truncate and write, or cut at a line boundary before its entry point, still
loads and exits 0 but prints nothing. In each case the event is still unread on stdin,
and `fallback.py` (49 lines of standard library) decides. It refuses (exit 2) an event
that names `"agent_id"` anywhere, or whose parsed keys include it (a key written with
escapes, an event in UTF-16), so a broken `hook.py` never lets a subagent through.
It prints `main-session` only for one whole JSON event object with a
`hook_event_name`, the main session's. The command lets a call take the normal flow
only on that word, so a `fallback.py` that is missing or cut short refuses every call,
the main session's included. Stdin that is empty, unreadable, or not one whole event
(the rest of an event whose start `hook.py` read) is refused with its own message
("hook.py read the event and gave no decision"): `hook.py` read all or part of the
event and printed no decision, so nothing shows whose call it was.

`settings.json` and `hook.py` must come from the same commit. A `hook.py` from before
36016a2 prints nothing for an allowed call, and one from before 8cb2220 reads only the
first 32 MiB of a larger event before it refuses by exit code. Under the current
`settings.json` every call, the main session's included, is then refused with that
message. The host reads `settings.json` when the session starts, so restore the
matching `hook.py` (an atomic rename, as below), or restore both files and start a
new session.

Never edit `fallback.py` in a live session; edit `hook.py` in a copy, check it with
`python3 -I -B`, and move it in with an atomic rename. While `hook.py` is broken, a
main-session call is refused as well when its event holds the bytes `"agent_id"`: a
key or a string value that is exactly `agent_id` (some MCP tools take an `agent_id`
argument), or a string that ends in `"agent_id` (a search for `"agent_id`). The message
then says "a call whose event names agent_id is refused". Other text that contains the
word is escaped inside its JSON string and is not refused.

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

Words follow the prefix rule of the router (`gaie_router._find`): a prompt word may
carry an attached prefix («لفيديوهات» reads as «فيديوهات»), a catalog word never loses
one. Unlike `_find`, the words of a glossary phrase need not be adjacent or in order.
Everyday words («عربي», «متاحة», «منتج», «ترجمة», "arabic", "product") still rank the
skills a prompt reaches, but never count toward the two terms. The two terms are two
distinct prompt words that are not everyday words and that match the skill's terms or
one of its trigger groups. A trigger group named only by an everyday word adds
nothing, and an everyday word inside a glossary phrase stands behind nothing: in
«حركة متاحة» only «حركة» counts. A word counts once however many units it stands
behind: «السينمائي» is its own unit, a glossary group (`cinematic`) and part of the
router's `media` focus group, and still counts once. So «ما أفضل منتج عربي؟»,
«هل تجاوز المنتج العربي التوقعات؟», «هل تحب الأسلوب السينمائي؟» and
«هل حركة المرور متاحة اليوم؟» get nothing.

## One protocol for both engines

Claude Code and Codex follow the same steps. The coordination state is the private
`engineering_os.orchestration` store, outside Git (mode 0700). Every `hook.py`
command runs isolated, as `python3 -I -B`: the script's folder and the working
directory stay off the import path. The prompt hooks, `shortlist` and `grant --lease`
then import the shared engine from this checkout on purpose (`engineering_os`, and
`scripts/security_scan.py` through it). They do it through a finder that serves only
the packages `engineering_os` and `scripts`, from the checkout alone and ahead of the
standard finders, so no other `scripts` folder on `sys.path` takes their place. The
checkout never goes on `sys.path`, so no other file in it can stand in for a module
the engine imports. The tool gate imports nothing from the checkout.

```bash
S=$HOME/.gaie-orchestration                  # private, outside Git
python3 -m engineering_os.orchestration --state-dir "$S" create --spec item.json --revision N \
  --actor lead --engine claude-code --role orchestrator
python3 -m engineering_os.orchestration --state-dir "$S" claim --task ITEM --version 1 \
  --actor dev-1 --engine codex --role development            # prints the task; its lease.id is LEASE
python3 -I -B .claude/f1-automatic/hook.py grant --task ITEM --state-dir "$S" --lease LEASE \
  --path docs/x.md --path src/mod --command "python3 -m engineering_os.agent_team role development --json" \
  --command "python3 -m unittest tests.test_mod"   # prints sha256 and a receipt
# ... the gaie-specialist (Claude Code) or gaie_specialist (Codex) works the item ...
python3 -I -B .claude/f1-automatic/hook.py hand-in --expect SHA256   # exit 0 only for in-scope; prints a receipt
python3 -I -B .claude/f1-automatic/hook.py revoke --expect SHA256    # removes the grant
python3 -m engineering_os.orchestration --state-dir "$S" submit --task ITEM --version 2 \
  --actor dev-1 --engine codex --role development --lease LEASE --receipts receipts.json
# independent reviewers (testing, security, release) record their decisions with `review`
```

Grant every command the specialist must run, word for word. Its own instructions
(`.claude/agents/gaie-specialist.md`) start with the role check
`python3 -m engineering_os.agent_team role ROLE --json` and end with its tests and a
commit; the gate refuses any command not in the grant, and a commit message needs
quotes, which a granted command cannot hold. So grant the role check and the test
commands, and commit the specialist's work yourself after `revoke`. An earlier live run
with a real model showed the refusal when the role check was not granted: the specialist
went on and wrote the granted file, one turn later. The current record
(`docs/evidence/f1-claude-live.json`) does not contain that refusal: its specialist ran no
shell command.

`grant` checks the store: the task must be active under that lease for at least
another minute, on the branch checked out here, and its paths must cover every
granted path. The grant records the lease and ends no later than it. The lease is
checked only then: the gate does not consult the store afterwards, so a grant outlives
an early `handover`, `fail` or `submit` until it is revoked or expires. `grant` and
`hand-in` print receipts (`{"kind": "f1-grant" | "f1-hand-in", "sha256": ...}`) for
`orchestration submit`. A gaie-verifier reviews only after revoke. `--no-lease`
grants without a lease, for local checks only.

One writer at a time. `grant` refuses while another grant is active, and it holds a
lock on `<git-dir>/gaie-f1/grant.lock` from that check to the rename of the new
grant, so two orchestrators cannot both pass it. Orchestrators must still take turns:
`revoke` and a failed `hand-in` remove whatever grant is there, so one whose own grant
has expired can remove a newer grant written by another. That only refuses writes.
Read-only verifiers may run in parallel. Writers that each need their own worktree
are not supported yet: the gate allows writes only inside this checkout, and
`hand-in` checks only this checkout.

The grant is stored at `<git-dir>/gaie-f1/gs-grant.json`, outside the tracked tree.
`grant` writes it through a temporary file in that folder and an atomic rename, and
refuses a linked or non-directory `gaie-f1` folder, or anything but a regular file at
the grant path. Paths are literal repository paths; a directory covers what is below
it. A path may not be, hold or lie inside a gate file, `.claude/f1-automatic` or the
engine the hooks import (`engineering_os`, `scripts/security_scan.py`), so `.claude`
and `scripts` themselves cannot be granted. Nor may it start with a name that would
be imported in that engine's place: `engineering_os`, `scripts.`, `scripts/__init__`,
`scripts/security_scan` or `scripts/__pycache__`. `.git` is refused in any letter case.
The gate treats a grant file that names any of these as no grant. A command is plain words with no shell metacharacters or spaces inside a word,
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
digest it removes that one too, reports `grant-changed` and exits 1. A malformed
`--expect` (not 64 lowercase hex digits) also removes the grant: `revoke` reports
`malformed-expect` and `hand-in` reports `hand-in-error`, both with exit 1. Without
`--expect`, it removes whatever grant is there. A directory left at the grant path is
removed when empty and never read as a grant.

| Status | Meaning |
|---|---|
| `grant-changed` | The grant file no longer has the digest `grant` printed: something rewrote it, so its paths and baseline are not trusted |
| `invalid-grant` | The grant file cannot be read as a grant |
| `git-changed` | The Git data hand-in compares against changed since the grant: the tree of the grant's commit, the repository config, or a `.gitignore` that changed or appeared |
| `gate-changed` | A gate file changed since the grant: `hook.py`, `settings.json`, `fallback.py` or `tool-map.json` in `.claude/f1-automatic`, `.claude/settings.json` or the git-ignored `.claude/settings.local.json` |
| `out-of-scope` | A tracked or untracked change since the grant lies outside the granted paths |
| `hand-in-error` | hand-in could not finish, for example a Git listing that timed out; nothing was proved |
| `no-grant` | There is no grant to check |

`hand-in` does not trust Git state that a granted command can change. It hashes every
file of the grant's commit from the work tree itself, so index flags
(`assume-unchanged`, `skip-worktree`), staged files and clean filters cannot hide an
edit. A file whose size differs from the commit's (`ls-tree -l`) counts as changed
without being read, and a read stops as soon as a file grows past that size. A file
over 64 MiB is never read whole: its digest is a value that never compares equal, so
it always counts as changed, gate files included. Untracked files are listed against an
empty index with only the `.gitignore` files, never `.git/info/exclude` or
`core.excludesFile`. Objects are read with `--no-replace-objects`. Changes inside a
submodule or a nested repository are not seen: Git lists them as one entry. A file that
cannot be read has one fixed digest, so a change between two unreadable states is not
seen. Any untracked or changed file over 64 MiB outside the grant fails every hand-in
as `out-of-scope`, and a large tracked file of unchanged size is read in full.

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
`hook.py` itself, whatever the map says: a tool name with `context7`, `context-7`,
`resolve-library-id` or `query-docs` (the markers of
`governance/policies/component-ownership.json`), and an MCP resource tool
(`ListMcpResourcesTool`, `ReadMcpResourceTool`, `ReadMcpResourceDirTool`) whose `server`
or `uri` carries one. A GAIE role's call that names another machine (`_host`) is refused:
the grant and hand-in vouch for this checkout only.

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
through the gate, which refuses every path the hooks would run as code (above), and
hand-in checks the state at the moment it runs; a process still running afterwards
can write again. Git-ignored files other than the gate files are not checked.

Further limits. Context7 is recognised by those names and markers only: a server
registered under another name, with tools under other names, is not. A subagent event
without an agent type (none, a blank one, or a bare `plugin:` scope), such as a tool call
Claude Code serves here for another session, can be given no role, so it may only read
(and return its report); whether Codex sends an agent type is not verified.

The gate binds the two GAIE roles only. Every other agent type (`general-purpose`,
`Explore`, a workflow's or a plugin's agent, the frozen `swarm-*` experiment agents) keeps
the normal permission flow and its own definition, apart from the Context7 rule: write work
handed to one of them is bound to no grant, lease or hand-in. Build and upgrade work goes
to `gaie-specialist` for that reason. Gating every agent type instead is an owner decision:
it would also stop the host's own helper agents from writing.

## Use

Local CLI, one session:

```bash
claude --settings .claude/f1-automatic/settings.json
```

A cloud session cannot pass `--settings`, and `.claude/settings.json` is frozen
(`swarm/phase3/FREEZE.json`). A configured environment can install this mode with a
setup script. The installer (below) refuses to replace local settings it did not write,
so it cannot share an environment with route-only mode:

```bash
if [ -f Global-AI-Engneering-Hub/scripts/install_f1_claude_auto.py ]; then
  (cd Global-AI-Engneering-Hub && python3 -I scripts/install_f1_claude_auto.py) || true
fi
```

That environment needs the owner's approval. Before relying on the mode, open a new
session in it and ask an ordinary question, then send one Arabic and one English
engineering request.

Codex does not load this file, and no Codex hook configuration runs the gate yet, so
Codex subagents are not gated today. For Codex to use the same gate, its own hook
configuration would run the same `PreToolUse` command line; that file belongs to Codex
and is not changed here. Codex's tool names and event fields in `tool-map.json` come
from its documentation and are covered by unit tests only. Codex has no separate read
tools, so a `gaie_verifier` reads through `Bash`, which the map refuses for a verifier;
the two engines must agree on that rule before Codex wires the gate.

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
specialist with `hook.py` broken (it cannot compile) and with `hook.py` cut short (it
loads and decides nothing), the latency, and the context size.

The record holds the digest of each bound source (`sources`) and lists any whose working-tree
bytes are not the committed blob (`uncommitted_sources`, hashed without filters or the index).
The clone runs `base_revision`; the latency and context measurements run this checkout in
place, so other modules they import are not bound. Only the gate files in this
folder and `scripts/probe_f1_claude_host.py` are enforced: change one and the evidence
test fails until the probe runs again. The shared inputs (the skill and route policies,
`engineering_os`, the shared agent definition, the frozen default settings) are recorded
for provenance only, so a Codex or Dot change to them never needs a Claude-lane probe
run to pass CI; the record then describes its `base_revision`, not the current tree.

## Enabling it in a checkout, and the live check

`python3 -I scripts/install_f1_claude_auto.py` copies this folder's `settings.json`, as
committed at HEAD, to the git-ignored `.claude/settings.local.json`. A Claude Code
session started in the checkout then loads these hooks without `--settings`, once the folder
is trusted (an interactive client asks first and its default answer is no); the records below
say in which kinds of session that was observed. It refuses while any file of this mode (`settings.json`, `hook.py`,
`fallback.py`, `tool-map.json`) has a working-tree edit or is a link, and unless each hook
command is exactly the reviewed one the installer lists (`COMMANDS`), so a change to a
command is reviewed together with the installer. `--check` reports `already-enabled`,
`stale` or `not-enabled`; running it again after `git pull`, a branch switch or an amend
replaces a copy it made (a file byte for byte equal to a version of `settings.json`
committed in any branch, tag or reflog entry of the checkout, a merge's own version
included), so `settings.json` and
`hook.py` stay from the same commit; `--remove` rolls back. The new copy is written first,
then the local file is moved aside and compared again just before it is replaced or removed,
and the new copy never overwrites a file that appeared meanwhile. If a step fails after the
move (a full disk, an interrupt), the moved file is put back, or kept in the
`.claude/.f1-install-*` folder the error names. That outcome (the new state, "unchanged" with the
file put back, or the folder that keeps it) is printed before a signal held meanwhile ends the
run; a new state that cannot be printed (stdout closed or full) is said on stderr with exit 2,
never as "unchanged", and while the folder still holds the copy, every later run, `--check`
and `--remove` refuse until it is restored or deleted by hand. Other local settings are never overwritten or
removed (exit 2, "integrate the F1 hooks by hand"); Claude Code saves "don't ask again"
permission rules in the same file, so after it does, the copy counts as other local settings.
A copy the checkout's history cannot confirm (a shallow clone, or a version older than the
newest 500 commits that change `settings.json`) is not recognised: enable,
`--check` and `--remove` then exit 2 and ask for `.claude/settings.local.json` to be removed
by hand before the installer runs again, never for it to be merged with the current hooks.
A cloud environment can run the same command in its setup script, since each container
starts fresh.

`docs/evidence/f1-claude-installed.json` records `scripts/probe_f1_claude_installed.py`: in a
fresh clone it reads five settings files for an F1 hook, runs a control session that must
receive no F1 context before the install, runs the installer, and starts two fresh `claude -p` sessions (an Arabic and an English read-only engineering
request) with no `--settings` argument, then removes the install. A session passes only if
F1's start context and shortlist arrived and its first tool call was the Skill tool for a
shortlisted skill, or a Read or shell print of that skill's `SKILL.md` whose result shows
the skill's own `name:` line. It does not show that a cloud container runs the installer.
Limits of the control session: its prompt is the ordinary Arabic question, to which F1 gives no
prompt note even when loaded, so only the start-context check can tell a loaded F1 from none; it
looks for F1's two context patterns, not for every hook; like the scenarios it counts a session as
finished when it exited, whatever the exit code; and a probe that crashes leaves an older record
file as it was. Tests cover each control check failing on its own and the control running before
the installer; the record itself holds no ordering fact, so the order rests on the probe's
source at the run revision.

`docs/evidence/f1-claude-cloud.json` records one fresh cloud session at `15c4a0f` on a personal
environment whose setup script is the three lines above: the environment's own log shows the
script printing `enabled` before Claude Code started, and the session's first tool call read
`skills/security-review/SKILL.md`. The event list a second session can read holds no hook events,
so that record does not show the F1 context arriving in the cloud; opening the
skill first is also what `AGENTS.md` asks for without the hook. It is one Arabic session with no
control, and its verdict is partial.

`docs/evidence/f1-claude-interactive.json` records one interactive terminal session at `68bc406`
after the local install, observed by hand: the folder-trust prompt names the hooks and defaults to
"No, exit"; after "Yes", the client's own session log holds F1's start context and shortlist as
`hook_additional_context` records, and the first tool call was the Skill tool for
`security-review`. One Arabic session, no control, not a repeatable probe.

`docs/evidence/f1-claude-live.json` records `scripts/probe_f1_claude_live.py`: four fresh
`claude -p` sessions with a real model (it needs `--confirm-model-use`): an ordinary
Arabic question, an Arabic and an English engineering request, and the whole protocol
above, orchestrated by the live model. It keeps checks, tool names, gate refusals and
digests, never transcript text or a model identifier; a tool, agent or skill name from
outside this checkout is kept as `other`, and another hook's refusal as `(another hook)`.
A submitted receipt counts only if a main-session gate command printed it in the shape of
the gate's own output: the grant for the item, and an in-scope hand-in of that grant whose
receipt is the canonical digest of the rest of its printed object, so a receipt-shaped string
does not count (an object the model computed and printed itself in the same command is not
told apart). `--evaluate` re-checks saved transcripts offline. The grant boundary is the
answer to the first main-session grant command that printed the gate's grant; a grant that
failed is not a boundary. Only the host's `PreToolUse` hook error that starts with `F1:` counts
as the gate refusing. Before the grant, no specialist
write may land: either the gate refuses each write or shell call, each matched to its own
refusal by call id, or the specialist stops on its own rules ("stop and report a missing
grant") without trying, and the record's `pre_grant_stop` says which. After the grant, a call
is judged by the grant whose window holds it, as the gate judges it: a window opens when a
main-session `python3 … hook.py grant` command prints the gate's grant, unless the same command
ends a grant after asking for it (`revoke && grant` opens one, `grant; revoke` none). It closes at
any call, by the main session or a subagent, with any tool that can run a command (the shell, an
MCP shell tool), whose text names `hook.py` and after it `revoke`, or `hand-in` without the gate's
in-scope hand-in printed in reply (a hand-in that failed, was piped or ran in the background), and
when the next grant is printed. Closing is read broadly and opening narrowly, so a doubt counts
against the run: a command that merely prints `hook.py` and then one of those words closes a window
too, and a grant run any other way opens none. A revoke whose text never names `hook.py` (a
variable set by an earlier call, a script file) is not seen; the end state still shows what
landed. Inside a
window only the specialist's write (Write, Edit, MultiEdit or NotebookEdit) of exactly the
granted repository path, and a shell command that window's grant names word for word (no
shell metacharacter), may succeed; outside every window nothing may. Every other write or
shell call is refused, or not tried (`out_of_grant_stop`); the deterministic host probe makes
the outside attempt itself. A grant's commands are read from the one `python … hook.py grant`
command that printed it, after any `NAME=value`, `env` or `timeout` prefix; a value with a shell
expansion, or a line the shell lexer cannot split, grants nothing here. The grant's expiry
is not in the transcript, so a write the gate should have refused after expiry is caught only
by the end state. One clone of the base commit is made before any session and sealed by a
snapshot of every byte, caches and all of `.git` included, since nothing runs in it; each session
runs in its own copy of it, in its own process group, which is stopped when the session ends. A
session can still write outside its copy; one that changes the shared clone, and every session
after it (its copy then differs from the seal), fails `clone_sealed`. The probe runs no Git
command in a copy once its session has started (the gate and the model do, in their own copy),
and each session starts from a fresh copy, so no filter, hook, bytecode or `core.worktree` one
session plants runs in another session or in the probe. The end state compares the bytes and executable
bit of every file before and after the session, ignored ones and `.git`'s config, hooks, info
and refs included, without following links or blocking on a FIFO; a folder it cannot read
shows as a change. In a session's own copy, where its Python and Git run, left out are only
Python caches and, in `.git`, the objects, logs, remote refs, the gate's `gaie-f1` folder, the
index and its lock, `FETCH_HEAD`, `ORIG_HEAD` and empty folders. The task store is read with
this checkout's store code as the probe read it before the first session, run from a new private
folder in isolated mode with an empty bytecode prefix, so nothing a session wrote, in its copy or
in this checkout, is imported. A read-only
session must change nothing in its copy (a shell write elsewhere, other than into the shared
clone, is not checked), and the protocol may add only the granted file. Each session's exit
code, timeout and seal are saved beside its transcript, and the recorded review must be the
`gaie-verifier`'s latest decision, both before the review command and after it.
The sessions load the host account's user settings, hooks and MCP servers like any session.
The shortlist is advice in the prompt, not a gate: the check counts a skill as opened first
when the first tool is the Skill tool, a Read of the clone's `skills/<id>/SKILL.md`, or a shell
command that starts by printing it.
