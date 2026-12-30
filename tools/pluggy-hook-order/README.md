# Pluggy hook order fixture

This fixture uses the reviewed pluggy 1.7.0 MIT package from pytest-dev/pluggy
without extra dependencies. Run the approved CPython executable with the
exact wheel name and digest in the checker.

```sh
/usr/bin/python3.13 -I -B tools/pluggy-hook-order/check.py \
  --wheel /approved/wheels/pluggy-1.7.0-py3-none-any.whl <<'JSON'
{"registration":["late","ordinary","early"],"remove":"ordinary","expected":["early","late"]}
JSON
```

The approved labels `early`, `ordinary` and `late` respectively implement
`tryfirst`, ordinary priority and `trylast`. Supply the actual registration
order, a registered label to remove or JSON null, and the expected final order.
Exit 0 is a match, 1 is an order difference, and 2 is a refusal.

F1's existing Governor runs the worker in a read-only namespace without
network or socket access. It processes only an in-memory fixture and never
loads external plugins, module paths, or project bootstrap scripts.
