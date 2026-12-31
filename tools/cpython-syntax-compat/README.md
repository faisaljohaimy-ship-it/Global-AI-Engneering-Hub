# CPython syntax compatibility

Check one UTF-8 source stream against an explicitly selected Python grammar version from 3.9 through 3.13. This is useful for checking whether a feature fits a project's minimum Python version. The check uses CPython's best-effort grammar targeting through ast.parse and reports whether it can build an AST.

    sh tools/cpython-syntax-compat/run.sh --target 3.10 < examples/change.py

Input is limited to 65,536 bytes. The parser reports a status and, on a syntax error, a line and column. Exit code 0 indicates that an AST was built, 1 indicates a syntax error and 2 indicates input or runtime refusal. A sandbox launch failure or deadline can return a separate process status.

Qualification uses Debian 13 amd64 CPython 3.13.5-2+deb13u5 and the runtime digests in runtime-lock.json. The lock records the corresponding canonical upstream release and the independently identified Debian build. A runtime update requires requalification.

The launcher gives the parser a read-only standard library and system ABI, its checker and lock, and the single input stream. It strips the environment, starts a fresh network namespace and uses a wall-clock deadline plus CPU and address-space limits. CPython runs in isolated mode with site initialization disabled. The input is passed only to ast.parse, and diagnostic output omits source text.

A successful result covers the parser's grammar decision on the qualified interpreter. Use a runtime-specific test suite for import availability, execution behavior and semantic checks. Use the dedicated tools for linting and type analysis.
