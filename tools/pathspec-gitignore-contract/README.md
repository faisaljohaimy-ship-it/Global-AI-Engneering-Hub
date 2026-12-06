# GitIgnoreSpec path-pattern contract

This gate uses PathSpec 1.1.1 by Caleb P. Burns and contributors, MIT licensed. The verified source commit is `ecf71a99ca739479d450b9830f43416ea0c519c7`. Keep the upstream license with the private tool artifact. [Release](https://github.com/cpburnz/python-pathspec/releases/tag/v1.1.1) · [License](https://github.com/cpburnz/python-pathspec/blob/ecf71a99ca739479d450b9830f43416ea0c519c7/LICENSE)

The official pure Python wheel has SHA-256 `a00ce642f577bf7f473932318056212bc4f8bfdf53128c78bbd5af0b9b20b189`. The runner verifies the exact wheel bytes and stages them in a fresh private mount. It uses PathSpec's simple backend with Python site startup disabled. No package installation, project config, or optional pattern engines are needed. [Official wheel](https://files.pythonhosted.org/packages/f1/d9/7fb5aa316bc299258e68c73ba3bddbc499654a07f151cba08f6153988714/pathspec-1.1.1-py3-none-any.whl)

A bounded JSON contract supplies pattern lines and expected match results.

```json
{
  "patterns": ["build/*", "!build/keep.txt"],
  "expectations": [
    {"path": "build/output.log", "ignored": true},
    {"path": "build/keep.txt", "ignored": false}
  ]
}
```

```sh
python3 tools/pathspec-gitignore-contract/check.py --wheel "$PATHSPEC_WHEEL" \
  --workspace "$WORKSPACE" --contract ignore-contract.json
python3 scripts/probe_pathspec_gitignore_contract.py "$PATHSPEC_WHEEL"
```

The gate checks at most 64 pattern lines and 64 explicitly supplied canonical relative POSIX paths. It refuses parent traversal and evaluates strings without filesystem walking, Git configuration, or network access. Exit 0 matches all expected decisions, exit 1 reports mismatched decisions, and exit 2 refuses an invalid contract or setup. Git worktree behavior involving tracked files, inherited excludes, and nested ignore files has its own scope.
