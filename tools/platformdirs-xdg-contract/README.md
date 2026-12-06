# platformdirs XDG contract

This offline fixture checks the reviewed MIT-licensed platformdirs 4.14.9
wheel against a fixed synthetic Unix HOME and XDG environment. Its pinned
Python runtime and wheel are verified before the Governor launches the
worker with a read-only filesystem boundary and no external networking.

Run `/usr/bin/python3.13 -I -B tools/platformdirs-xdg-contract/check.py --wheels /approved/wheels`.
The `explicit` profile uses four absolute XDG paths. The `fallback` profile
exercises default locations with relative, empty, and absent overrides.
The worker requests no directory creation.

Exit 0 means the four synthetic paths matched. Exit 1 identifies a contract
mismatch. `--expect wrong-cache` exercises that outcome. Exit 2 indicates a
refused artifact or missing isolation. The fixture covers data, configuration,
cache, and state. Runtime and media paths are outside its scope.
