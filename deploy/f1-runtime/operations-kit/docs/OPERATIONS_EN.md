# F1 operations helper

This helper supports the pinned **0.2.3** runtime, commit
`c3055ab0234bc19c8510acffc8cf71811538ecfc`, using only Python's standard library.
The source is not modified and no service or network listener is installed by the
helper. Run state operations as the same OS user that owns the runtime state.

## Snapshot and dashboard

```sh
python3 tools/f1ops.py snapshot --source /opt/f1/hub \
  --state-dir /var/lib/f1-runtime --output /var/lib/f1-evidence/status.json
python3 tools/f1ops.py dashboard --snapshot /var/lib/f1-evidence/status.json \
  --output /var/lib/f1-evidence/dashboard.html
```

The output parent must already exist. The HTML is a private, standalone export.
Open it in a browser or transfer it privately to the operator's device. It makes
no HTTP request and shows when the measurement is older than 120 seconds. The
JSON file picker imports a more recent export; it is not a live connection. Its
age timer does not refresh measurements. No public port or change to
`PrivateNetwork=true` is needed.

`snapshot` checks the byte hashes of `engineering_os/runtime.py`, `__init__.py`
and `VERSION`, then executes the existing `status --json` CLI. It preserves that
raw status. The runtime's status path opens SQLite and may update internal
metadata: this command is operationally observational, not a strictly immutable
file read. A null observed Git SHA is explicitly unknown; core hash verification
does not prove the entire checkout's identity. A nonnull, different HEAD is
rejected. The dashboard cannot establish external uptime or a completed soak.

## Online backup

```sh
python3 tools/f1ops.py backup --source /opt/f1/hub \
  --state-dir /var/lib/f1-runtime --output /var/lib/f1-evidence/backup-YYYYMMDD-HHMM
python3 tools/f1ops.py verify-backup \
  --backup /var/lib/f1-evidence/backup-YYYYMMDD-HHMM
```

The output directory must not exist. SQLite's backup API captures a consistent
committed database, including WAL contents. Copying `runtime.db` alone from a
running service is not an equivalent backup. Backup attempts have a 60-second
time budget, produce a standalone database in DELETE journal mode, and check
integrity, schema, size and SHA-256. Paths containing symlinks are refused.

The manifest records version identity only when `--source` was provided and
verified. Without it, the expected release is recorded but the observed version
remains null. Checksums detect corruption; they do not authenticate an untrusted
backup supplier.

**Backups contain complete private task payloads, results and checkpoints.** They
must remain private. The helper's JSON console summaries contain counts and
checksums, not those task contents. Do not place backups in Git or publish them
alongside the distributable kit.

## Optional scheduled backup with bounded storage admission

```sh
python3 tools/f1ops.py scheduled-backup --source /opt/f1/hub \
  --state-dir /var/lib/f1-runtime --directory /var/lib/f1-backups --keep 7
```

The backup parent must already exist, be owned by the current user with mode
0700, and be outside the live state directory. This command is suitable for an
**opt-in** daily timer after a verified restore drill. It uses a nonblocking
local lock, unique timestamped names and a strict scheduler marker.

**`--keep 7` is a capacity limit, not automatic rotation.** The first seven
scheduled runs can create backups. An eighth run returns exit status 2 without
creating or deleting a backup. Inspect and move old backups to separate private
archival storage before capacity is reached. Timer failures must be monitored;
leaving the capacity full means newer changes have no new scheduled backup.

Nothing is automatically pruned. Manual backups, unknown files, symlinks,
malformed manifests and incomplete directories are preserved and reported.
Generated-name incomplete entries reserve a slot so interrupted runs cannot
accumulate without bound. The slot limit can be 1–31; the default is 7. This
limits the number of scheduled copies, **not bytes per database** or unrelated
files in the backup directory. Keep filesystem free-space monitoring enabled.

## Restore to a new offline directory

```sh
python3 tools/f1ops.py restore \
  --backup /var/lib/f1-evidence/backup-YYYYMMDD-HHMM \
  --destination /var/lib/f1-runtime-restored-YYYYMMDD-HHMM
```

Restore verifies the source, creates a **new** mode-0700 directory and a
mode-0600 database, checks byte identity and database integrity, and starts no
service. Existing destinations are refused even when empty. There is no archive
extraction or automatic replacement of the live state directory.

Before an operator activates restored state, stop the original service, preserve
the current state for rollback, confirm the owning user and system clock, and
follow the kit's controlled activation procedure. Leases and locks retain their
captured deadlines; the runtime recovers them after expiry. Restoring an older
snapshot loses changes after capture and can replay external effects. Every
future external handler must use its task key for idempotency; do not run the old
and restored queues against the same external effects concurrently.

## Acceptance tests

```sh
F1_SOURCE=/path/to/reviewed/hub PYTHONDONTWRITEBYTECODE=1 \
  python3 -m unittest discover -s tests -p test_f1ops.py -v
```

Tests use temporary directories only. They exercise the real pinned status CLI,
online backup while another transaction is uncommitted, corruption rejection,
source pin checks, safe restore and resumed task execution, private modes,
existing-state and symlink refusal, stale/missing timestamps and HTML escaping.
They do not test external hosting or 48-hour continuity.
