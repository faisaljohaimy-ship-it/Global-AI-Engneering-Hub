# OpenAI Codex skill validator

The vendored script is unchanged from OpenAI Codex revision
`ee3e35fbdea4dc0a009b2bcf700cbe473d3b3596`. The adjacent Apache-2.0 license
and upstream notice are included. Its SHA-256 is
`c00bc75b31db6df63970d320a226bcc5467e71130d9e170826c33337a36e31e7`.

Run `python3 tools/openai-skill-validator/check.py <candidate-directory>`
in a reviewed Python 3 environment with PyYAML 6.0.3. The wrapper validates
one bounded UTF-8 file in a disposable directory, with a scrubbed environment
and a timeout. Run intake checks in the existing read-only, no-network sandbox.
The operation parses a manifest and does not execute candidate instructions.

[Pinned source](https://github.com/openai/codex/blob/ee3e35fbdea4dc0a009b2bcf700cbe473d3b3596/codex-rs/skills/src/assets/samples/skill-creator/scripts/quick_validate.py)
