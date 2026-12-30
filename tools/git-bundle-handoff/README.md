# Git bundle prerequisites

Use this check with an authorized, stable SHA-1 receiver Git directory and a version-2 incremental Git bundle. It checks the bundle header and whether each listed prerequisite commit exists and is reachable from the receiver's local refs or HEAD. It follows at most 4,096 receiver commits. Verify pack payload integrity and bundle origin separately before import.

## Pinned runtime

Use Debian trixie Linux amd64 packages authenticated by the Debian archive keyring. Verify the signed Release document and package index before comparing each archive SHA-256 and extracting it. Place the files below together in the runtime directory, copying the underlying files for versioned shared-library symlinks. The adapter verifies the byte count and SHA-256 of each file.

| Debian package | Version | Runtime files |
| --- | --- | --- |
| git | 1:2.47.3-0+deb13u1 | git |
| libc6 | 2.41-12+deb13u5 | ld-linux-x86-64.so.2, libc.so.6 |
| libpcre2-8-0 | 10.46-1~deb13u3 | libpcre2-8.so.0 |
| zlib1g | 1:1.3.dfsg+really1.3.1-1+deb13u1 | libz.so.1 |

The Bubblewrap profile mounts the reviewed ELF dependency closure and read-only input snapshots. It has no network, shell, Git remote helpers, repository hooks, or inherited Git settings. It expects one small receiver with a complete local object store, loose or packed refs, up to 64 MiB of objects and a bundle up to 64 MiB. Alternate stores, linked worktrees, shallow history, partial clones and non-SHA-1 repositories are outside this profile.

~~~sh
python3 tools/git-bundle-handoff/check.py --runtime /path/to/reviewed/runtime --workspace /path/to/authorized/workspace --bundle handoff.bundle --receiver receiver.git
python3 scripts/probe_git_bundle_handoff.py /path/to/reviewed/runtime
~~~

Exit 0 confirms prerequisite availability, exit 1 reports missing or unreachable prerequisites, and exit 2 indicates an unsupported input or unavailable check.

Git is GPL-2.0-only. Debian applies distribution patches to this source package. The upstream manual and reviewed baseline source define the command's scope. [Debian security tracker](https://security-tracker.debian.org/tracker/source-package/git) · [Git manual](https://git-scm.com/docs/git-bundle/2.47.3) · [upstream verifier](https://github.com/git/git/blob/a52a24e03c8c711f1d5e252fba78f9276908129b/bundle.c) · [license](https://github.com/git/git/blob/a52a24e03c8c711f1d5e252fba78f9276908129b/COPYING)
