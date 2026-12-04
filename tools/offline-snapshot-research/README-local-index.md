# Offline snapshot citation index

Use the private FTS5 cache when you will search the same authorized local snapshots repeatedly. Each query repeats the exact explicit source list. The existing one-shot lexical search remains available for ad hoc work and supplies the current results if the index is missing, stale or unreadable.

The index stores source-relative paths, identity metadata, digests and hashes of normalized search tokens. Queries recover source quotes directly from the approved files. They check the identity of every authorized source before and after selection. The tool reopens cited files, verifies their complete SHA-256 digests and verifies the exact line and requested terms before returning a citation. To refresh an index after a snapshot changes, repeat the build command. A failed build preserves the existing cache. Building at an existing path requires the index format header.

Use Python 3.11+ with SQLite FTS5 and database serialization enabled. Inputs inherit the lexical tool's path and credential checks. Supply between one and 64 explicit paths, at most 256 KiB per file and 1 MiB total. The builder caps the corpus at 20,000 lines and the database at 16 MiB. Use an owner-only, mode 0700 directory for the index and a new or previously built filename ending in .sqlite3. Treat the cache as private derived data. The checksum detects accidental corruption.

From the project root, with an existing absolute private directory in the SNAPSHOT_CACHE variable:

    python3 -I -B tools/offline-snapshot-research/index_local.py build \
      --root "$PWD" --source AGENTS.md --source ARCHITECTURE.md \
      --index "$SNAPSHOT_CACHE/f1.sqlite3"

    printf '%s' 'read only' |
      python3 -I -B tools/offline-snapshot-research/index_local.py query \
        --root "$PWD" --source AGENTS.md --source ARCHITECTURE.md \
        --index "$SNAPSHOT_CACHE/f1.sqlite3"

Inspect the returned mode and optional fallback reason. SQLite FTS5 runs in the local command process.
