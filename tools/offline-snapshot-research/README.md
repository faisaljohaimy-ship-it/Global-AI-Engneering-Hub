# Offline snapshot research

This deterministic research tool reads explicitly approved local text and provides one-based line citations and SHA-256 digests. It runs with Python's standard library on Linux. It invokes neither a subprocess nor a model, and has no network client.

```sh
printf '%s\n' 'rollback review' | python3 -I -B tools/offline-snapshot-research/search.py \
  --root /absolute/approved-snapshots --source policy.md
```

For capability discovery, explicitly authorize one or more literal `--definition-scope` values:

| Scope | Files read |
| --- | --- |
| `.agents/skills` | Shallow `<slug>/SKILL.md` |
| `.codex/agents` | Shallow `<slug>.toml` definitions |
| `.agents/plugins/marketplace.json` | One marketplace metadata file |

The tool parses no manifest format and follows no link. Explicit supported definition paths also work as `--source`. Hidden configuration, environment files, Git internals, obvious credential data, symlinks, hardlinks and special files are refused or skipped before discovery. Credential screening is a backstop. Use only a corpus that has already been cleared for disclosure to the calling session.

Each token must occur on the same line, with Unicode case folding and Arabic letter and diacritic normalization. Matches are sorted by relative path and line number. At most 12 citations are returned. The limits are 64 source files, 256 KiB per file, 1 MiB total, 256 query bytes, and 128 directory entries per exact scope. The caller supplies the authorization for the root and paths.

Run the qualification from this deliverable directory with a read-only ancestor and no network:

```sh
lab="$(pwd -P)"
bwrap --unshare-net --ro-bind / / --bind "$lab" "$lab" --proc /proc --dev /dev \
  --chdir "$lab" --setenv TMPDIR "$lab" -- python3 -I -B scripts/probe_offline_snapshot_research.py
```
