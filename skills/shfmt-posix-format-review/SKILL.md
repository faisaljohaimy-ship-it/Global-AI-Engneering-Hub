---
name: shfmt-posix-format-review
description: Verify the two-space POSIX formatting of one authorized shell fixture with the pinned offline shfmt binary.
license: MIT
---

1. Choose one authorized UTF-8 shell fixture of at most 64 KiB. Pass its relative path under the approved workspace.
2. Use the [reviewed shfmt binary](../../tools/shfmt-posix-format/README.md) to compare it with the two-space POSIX profile.

   ```sh
   python3 -I -B tools/shfmt-posix-format/check.py --shfmt "$F1_SHFMT" \
     --workspace "$AUTHORIZED_FIXTURES" --script example.sh
   ```

3. Report the formatter version, byte counts, and status. Exit 0 matches the profile, exit 1 reports formatting drift, and exit 2 means the fixture or runtime was refused. The fixture goes to the formatter as data over stdin in a networkless sandbox. The operation compares layout and POSIX syntax.
