# ShellCheck Bash lint

This adapter uses the official Linux x86-64 ShellCheck v0.12.0 release.
ShellCheck is by Vidar Holen and contributors and is available under
[GNU GPL v3](https://github.com/koalaman/shellcheck/blob/5e068a5700cfc7e21db525029ec393626d36fbd4/LICENSE).
Obtain the executable privately from the [official release](https://github.com/koalaman/shellcheck/releases/tag/v0.12.0).
F1 does not redistribute it.

- Release archive SHA-256 `28827970d4166f58329182a0593f506ea54b40e34f18414ff43392baff9dc754`
- Executable SHA-256 `2e1c33d3178d2638978618a20bdb9d0dc099899d2570d91a6f5cc37224aece46`

The Python 3.11+ adapter reads a bounded UTF-8 file and gives it to ShellCheck
on standard input inside a network-isolated bubblewrap sandbox. No workspace
files are mounted there. It reports JSON diagnostics without evaluating shell
commands, loading RC files, or following other sources. The upstream release
provides the static analyzer. The F1 fixture checks diagnostic SC2086 before
and after the targeted correction.
