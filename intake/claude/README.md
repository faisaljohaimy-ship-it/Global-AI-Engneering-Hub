# Claude-lane intake (staging)

The lane split in PR #72 gives Claude Code the Anthropic and Google/Gemini sources and
the documents and media, data and AI evaluation, observability and model-cost gaps.
Codex is the only writer of the shared index (`governance/policies/skill-fabric.json`),
its schema and its canonical IDs. This folder stages Claude-lane items for Codex to
consolidate. Nothing here is selected by a live session until Codex moves it into the
shared index and `skills/`.

يوزّع طلب الدمج #72 المصادر بين المحرّكين. هذا المجلد يجهّز عناصر مسار Claude، ثم يدمجها
Codex في الفهرس المشترك، وهو الكاتب الوحيد له. لا تختار أي جلسة هذه العناصر قبل الدمج.

## Contents

| Path | What it is |
|---|---|
| `manifest.json` | The proposed skill rows, the shared-intake records in #72's schema, and every reviewed candidate with its disposition and reason. |
| `skills/docs-sync-audit/` | GitHub's skill and checker (MIT), unchanged from `github/awesome-copilot@ff824dd6`. It checks documentation against the code: missing scripts, broken relative links, and environment names in either direction. |
| `skills/session-usage-report/` | Anthropic's session analyzer (Apache-2.0), unchanged from `anthropics/claude-plugins-official@5f07a0a7`, with an F1 skill that keeps its output private. It measures model calls, tokens and cache use. |
| `skills/otel-trace-check/` | An F1 checker that runs OpenTelemetry SDK 1.45.2, hash-pinned, with only the in-memory exporter. It checks span structure against a contract. |
| `qualify.py` | Runs each tool on synthetic data the way its SKILL.md says to run it, checks selection through `engineering_os.on_demand`, and writes `docs/evidence/f1-claude-intake.json`. |

## Run

```sh
python3 -m unittest tests.test_f1_claude_intake
# The span check needs the pinned SDK in a private environment outside Git:
python3 -m venv "$VENV" && "$VENV/bin/pip" install --require-hashes -r intake/claude/skills/otel-trace-check/requirements.lock
GAIE_F1_OTEL_PYTHON="$VENV/bin/python" python3 -I -B intake/claude/qualify.py --write
```

## Consolidation by Codex

1. Copy each `proposed_skill_rows` entry into `skill-fabric.json` and its folder into `skills/<id>/`.
2. Install each tool under the `local_tool` id, using the `shared_intake` record's provenance and hashes.
3. Run `python3 hub.py route` with the AR and EN prompts in `qualify.SELECTION_CASES`.

`qualify.consolidated()` copies the canonical skills and this lane's folders into a temporary
root, writes the merged policy beside them, and points `skill_fabric` at that copy. So the
shared loader validates the rows and `on_demand_skill` selects them, ambiguity error
included. The repository files stay unchanged.

## Limits

- All fixtures are synthetic. No model, network or real transcript is used.
- The analyzer's raw JSON quotes prompt text. The skill writes it only under `$GAIE_HOME`, never into Git.
- Being staged here is not readiness. `counted_as_ready` stays false until the rows are consolidated and selected in a fresh native session.
