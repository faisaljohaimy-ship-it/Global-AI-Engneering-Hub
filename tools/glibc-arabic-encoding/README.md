# Arabic Windows-1256 verification

This check compares a Windows-1256 snapshot against a separately trusted UTF-8 SHA-256. It reads at most 32 KiB from a regular file below the selected workspace. Input path components cannot be symlinks. Plaintext is kept out of the output.

Use the x86-64 Debian `libc-bin` and `libc6` archives pinned in `runtime-lock.json`. Verify the archives against the listed SHA-256, extract them privately, and copy `usr/bin/iconv`, `usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2`, `usr/lib/x86_64-linux-gnu/libc.so.6`, and `usr/lib/x86_64-linux-gnu/gconv/CP1256.so` to one private directory. The pin was derived from a `Packages.xz` index checked against the Debian archive keyring's signed `InRelease`. The GNU C Library packaging is distributed under LGPL-2.1-or-later except for separately identified files in Debian's copyright notice.

Run `python3 tools/glibc-arabic-encoding/check.py --workspace PATH --runtime PATH --expected-utf8-sha256 HEX SNAPSHOT`. It copies the exact pinned runtime bytes to read-only mounts in a private Bubblewrap network namespace. Only the Windows-1256 converter and its runtime dependencies are mounted. This is an encoding audit and leaves the snapshot unchanged.
