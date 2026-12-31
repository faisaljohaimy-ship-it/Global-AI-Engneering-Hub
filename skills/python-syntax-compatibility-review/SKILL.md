---
name: python-syntax-compatibility-review
description: Check one authorized Python source against an explicit Python grammar version with the pinned CPython AST parser.
license: MIT
---

1. Identify one caller-approved regular UTF-8 Python file or source excerpt, at most 65,536 bytes. If selecting a file, resolve it inside the current authorized checkout and exclude symbolic links. Use the requested Python grammar or the project's documented minimum when the request refers to it. Clarify an unspecified target when the project has several supported minima.
2. Use the [qualified Debian amd64 CPython runtime and Bubblewrap launcher](../../tools/cpython-syntax-compat/README.md). For example, run the following command with the approved file path supplied by the host.

       sh tools/cpython-syntax-compat/run.sh --target 3.10 < "$approved_source"

3. Targets are Python 3.9 through 3.13. Report the selected target and the parsed status. Exit 0 reports a compatible AST, exit 1 reports a syntax rejection with line and column, and exit 2 reports input or runtime refusal. If the sandbox or runtime pin is unavailable, report the check as unverified.
4. Use the result for grammar compatibility only. The parser consumes source as data and reports no source contents. Leave source files untouched. Runtime behavior, import resolution, linting, and type checking use their own checks.
