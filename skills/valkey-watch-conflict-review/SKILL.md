---
name: valkey-watch-conflict-review
description: Exercise a fixed Valkey optimistic transaction on a private local UNIX socket and review commit versus conflict.
license: MIT
---

1. Confirm the authorized task is a synthetic Valkey WATCH/EXEC check. Use scenario isolated for one unchanged watch or conflict for a second fixture client updating the watched key.
2. Verify the pinned Debian Valkey executable and liblzf from the evidence. In a read-only, no-network sandbox with a ten-second limit, run python3 -I -B tools/valkey-watch-conflict/check.py --server VALKEY_BINARY --liblzf LIBLZF --scenario conflict --expect abort.
3. Report the local socket scope, observed decision and whether the staged value was written. Exit 0 matches the expectation, exit 1 finds a mismatch, and exit 2 means invalid input or runtime.
4. The fixture has fixed keys and commands, two synthetic local clients and no persistence. It never connects to an existing instance or accepts commands from the caller.
