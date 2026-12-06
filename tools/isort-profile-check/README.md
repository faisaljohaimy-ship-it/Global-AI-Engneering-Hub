# isort synthetic import profile

The checker compares an authorized UTF-8 Python fixture to the result of `isort.api.sort_code_string`. It passes a fixed Black profile to the library with Python 3.13 standard-library categorization and the ordered sections `FUTURE`, `STDLIB`, `THIRDPARTY`, `GAIESDK`, `FIRSTPARTY`, `LOCALFOLDER`. The fixture package `gaie_fixture_sdk` occupies the dedicated `GAIESDK` section. `foreign_fixture` and `fixture_app` exercise third-party and first-party grouping. The result includes the first difference line and a digest without printing or rewriting the fixture.

The worker receives verified read-only copies of one bounded source and the two wheels in a Bubblewrap namespace with no network. The checker treats the source as text and validates its syntax without importing the fixture or executing its contents. Explicit configuration, an empty source directory search list, an isolated interpreter and the mount boundary keep repository and user settings out of the run. The wrapper refuses symlinks, hard links, invalid syntax, overlarge data and isort control text such as `isort: off`.

The existing F1 Ruff tool checks undefined names and unused imports with F821 and F401. isort and Ruff can both sort imports, so the dedicated route is reserved for a request about this specific isort profile and section contract.

| Official pure-Python wheel | SHA-256 |
| --- | --- |
| `isort-9.0.2-py3-none-any.whl` | `6c29deeb39698a8717823b7f75b2ac58c5e8ab8dcf6cf31205a72a6617fb454e` |
| `mypy_extensions-1.1.0-py3-none-any.whl` | `1be4cccdb0f2482337c4743e60421de3a356cd97508abadd57d47403e94f5505` |

Use the official [isort 9.0.2](https://pypi.org/project/isort/9.0.2/) and [mypy-extensions 1.1.0](https://pypi.org/project/mypy-extensions/1.1.0/) wheels in a private directory. The exact CPython and system-library runtime reviewed here is Debian 13 x86-64. The installed source notices use MIT for both packages.

```bash
python3 -I -S -B tools/isort-profile-check/check.py --workspace /authorized/fixtures --runtime /reviewed/wheels fixture.py
python3 -I -S -B scripts/probe_isort_profile_check.py /reviewed/wheels
```
