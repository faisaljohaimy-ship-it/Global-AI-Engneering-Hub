# F1 route-only test mode (Claude Code)

A separate test mode that proves which F1 skill a request selects, records that choice
and stops. It runs no model turn, skill, agent, repository attach or clone, and no MCP
call. Normal sessions never load it, so the normal F1 flow is unchanged: `gaie-audit`
still runs its review in the `gaie-verifier` subagent.

وضع اختبار منفصل: يمرّر الطلب على موجّه F1 المحلي، ويسجّل المهارة المختارة في إيصال خاص،
ثم يوقف الطلب قبل النموذج. لا يُحمَّل في الجلسات العادية، فتبقى مراجعة `gaie-verifier`
في التدقيق العادي كما هي.

## Why it exists

On 2026-12-04 a new cloud session at `a42266a` received only «افحص سديد للقراءة فقط».
F1 worked: the session ran `python3 hub.py route` first and selected `gaie-audit`.
It then ran `gaie-verifier` twice, attached and cloned the project repository, and
was interrupted by the operating session. The owner had excluded agents for that
test, but nothing in the session enforced it:

- `.claude/skills/gaie-audit/SKILL.md` declares `context: fork` and
  `agent: gaie-verifier`, so the host runs the skill inside that subagent by design.
- The forked run stopped because no checkout was passed. The session then resolved
  the target itself and invoked `gaie-verifier` explicitly, as the skill describes.
- The exclusion was given to the operating session only. The test session received
  the owner's words and no restriction.
- `.claude/settings.json` holds only the swarm gate, which exits 0 where `swk-hook`
  is not installed. That file is frozen (`swarm/phase3/FREEZE.json`), so this mode
  does not touch it.

## What it does

| Hook | Effect |
|---|---|
| `UserPromptSubmit` → `hook.py prompt` | Classifies and routes the prompt with `engineering_os.gaie_router` (no model), writes a receipt, and blocks the prompt (`decision: block`, `continue: false`). |
| `PreToolUse` (`*`) → `hook.py tool` | Refuses every tool call, MCP tools included. A second barrier only. |

Both commands end in `|| exit 2`: any failure blocks instead of passing through.

The receipt is written to `$GAIE_HOME/f1-route-only/` (default `~/.gaie`; refused
inside a Git work tree; directory 0700, file 0600). It holds the hub revision, the
prompt's SHA-256 and length (never its text), the route (classification, status,
intent, engine, skill, project), the selected skill file's SHA-256, the subagent that
skill runs in during normal mode, and its own SHA-256. The block message names the
skill and the receipt digest and never repeats the prompt.

## Use

Local CLI, one session:

```bash
claude --settings .claude/f1-route-only/settings.json
```

A cloud session cannot pass `--settings`. It needs a separate test environment whose
setup script installs the file as the checkout's local settings, refusing to replace
an existing one:

```bash
if [ -d Global-AI-Engneering-Hub ]; then (cd Global-AI-Engneering-Hub && test ! -e .claude/settings.local.json \
  && cp .claude/f1-route-only/settings.json .claude/settings.local.json \
  && echo .claude/settings.local.json >> .git/info/exclude); fi
```

That environment, and any live session in it, needs the owner's approval. Whether a
cloud session loads local settings has not been observed yet. In a new session,
send a harmless probe first: if it is not blocked, the mode is not active, so do not
send an engineering request.

## Verify without a model

```bash
python3 -m unittest -v tests.test_f1_route_only
```

The tests run the registered commands through `sh -c` as the host does. They cover
Arabic and English engineering requests, an ordinary question, prompt privacy,
refusal of every tool call the 2026-12-04 session made, fail-closed errors, and that
no default configuration loads this mode.
