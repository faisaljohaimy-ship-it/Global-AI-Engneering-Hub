# RapidFuzz synthetic label ranking

This fixture checks the ordering of explicit label candidates using unit-cost Levenshtein distance over NFC Unicode code points. Equal distances keep the original candidate order. Case, spaces and diacritics are significant.

```json
{
  "query": "ملف",
  "labels": ["مرف", "خلف", "ملف", "ملفات"],
  "expected_order": [2, 0, 1, 3],
  "expected_distances": [0, 1, 1, 2]
}
```

Use the exact reviewed RapidFuzz wheel from `requirements.lock` and verify the host and wheel byte hashes in `runtime-lock.json`. The checker uses compiled `metrics_cpp` and reads the one authorized JSON fixture. Its report carries ranked indices and distances. Run with read-only sources and runtime, a private writable fixture directory, and a fresh network namespace.

```sh
/path/to/reviewed-venv/bin/python -I -B tools/rapidfuzz-label-ranking/check.py WORKSPACE fixture.json
/path/to/reviewed-venv/bin/python -I -B scripts/probe_rapidfuzz_label_ranking.py
```

The publisher wheel retains its MIT license. The scoped evidence pins the compiled modules and native host libraries loaded during the fixture. [Wheel release](https://pypi.org/project/RapidFuzz/3.14.7/) · [Attested build source license](https://github.com/rapidfuzz/RapidFuzz/blob/9eda587d993b86f04ba2433d4e07ddcb1a2b851a/LICENSE)
