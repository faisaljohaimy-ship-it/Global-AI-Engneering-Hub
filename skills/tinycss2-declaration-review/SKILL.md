---
name: tinycss2-declaration-review
description: Audit ordered literal CSS declarations, logical RTL properties, and important flags in an explicitly scoped tinycss2 contract.
---

For a request identifying tinycss2 and a CSS declaration contract, use
`tools/css-declaration-contract/check.py` with the reviewed wheel set and a
small synthetic contract on standard input. Report source order, names, values,
and important flags that disagree. Preserve duplicate declarations and custom
property case when comparing expected results.

Limit the check to literal declarations and the approved input. Stylesheets,
external assets, CSS functions, rendering, and cascade validation are outside
this check's scope.
