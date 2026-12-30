# JUnit report budget

This adapter uses upstream defusedxml `0.7.1` from the hash-pinned official wheel. Its upstream license is PSF. Put the reviewed wheel in private local storage and install with `pip install --no-index --find-links "$WHEELHOUSE" --require-hashes -r tools/junit-report-budget/requirements.lock`. [Publisher source](https://github.com/tiran/defusedxml/tree/ebff1b493751e2f0775314bdd4188d64f07ea184) · [Wheel and license](https://pypi.org/project/defusedxml/0.7.1/)

Mount one authorized report scope read-only with no network. The parser refuses DTDs, entities and external resolutions. It counts observed test case elements and excludes skipped cases from the execution minimum. It emits totals without test names, logs, or traces. The report must be unnamespaced JUnit XML. Exit 0 means within budget, 1 means a count or outcome misses the budget, and 2 indicates unusable input or setup.
