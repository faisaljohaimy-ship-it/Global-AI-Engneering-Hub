# polib GNU MO runtime check

This fixture uses official polib 1.2.0 to compile a small synthetic Arabic PO catalogue into GNU MO bytes in memory. Python's standard GNUTranslations reader exercises distinct contexts for the same source message, Arabic plural cases, fallback strings and exclusion of fuzzy and obsolete entries. A negative fixture collapses two contexts to one translation and must fail the lookup check even when the MO artifact digest matches.

Use reviewed Debian CPython 3.13.5 on Linux x86-64 with Bubblewrap and the exact `polib-1.2.0-py2.py3-none-any.whl` listed in the launcher. The wheel contains the single `polib.py` module and MIT license from the publisher's tagged release at `f7854ac57527485f665ff6b58f4374d5516b25dc`. Keep the publisher's wheel license when reusing it. The launcher ships no third-party source or wheel.

The launcher verifies its interpreter and wheel digests. Its worker loads only the bundled synthetic fixture and the pinned wheel in a fresh Bubblewrap namespace with loopback as its sole network interface and an empty inherited environment. It writes no compiled catalogue to the project or host and accepts only the two explicitly defined synthetic fixtures.

Run the acceptance suite with a reviewed local wheel:

```bash
/usr/bin/python3.13 -I -B scripts/probe_polib_mo_runtime.py \
  --wheel /approved/wheels/polib-1.2.0-py2.py3-none-any.whl
```

For a single check, run `tools/polib-mo-runtime/check.py` with the same wheel, an expected lowercase SHA-256 via `--expected-sha256`, and optional `--fixture canonical` or `--fixture collapsed-context`. The canonical digest on the reviewed runtime is `203f7976a7b39bbfef4bdc4d1cb241dad844292f6ed0e786e736fdedaba45a17`.

Exit codes are 0 for a matching digest and lookups, 1 for a mismatch and 2 for a refusal. The report includes the digest, number of lookups and failed lookup names.
