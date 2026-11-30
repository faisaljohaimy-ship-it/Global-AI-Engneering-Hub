# Incremental Python testing

Run `python3 scripts/plan_changed_tests.py --base HEAD` to preview the affected
Python modules before a local test iteration. Use the merge-base SHA to include
branch changes, or `--run` to execute the displayed command and return its exit
status. The comparison includes staged, unstaged and untracked non-ignored files.
Tests execute the working-tree contents. To test the staged version of a file
that differs from the working tree, use a separate checkout of that version.

The planner reads Python imports through the AST and follows transitive
dependencies. It adds test bindings from `governance/layers.json`. Changes outside
the indexed packages, unreadable source, deleted files and changes with no known
test mapping select full Python discovery. The selection is scoped to declared
imports and layer bindings. Dynamic loading and subprocess, JavaScript, browser,
provider and release checks still require their designated suites and CI gates.

Engineering Memory reuses normalized terms within an open private store. It
refreshes source evidence on each retrieval and clears cached terms when the
stored state changes.
