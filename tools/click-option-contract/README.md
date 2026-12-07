# Click option contract

Use the official `click-8.5.1-py3-none-any.whl` from pallets/click under the
BSD-3-Clause license. The wheel and CPython executable hashes are pinned in the
checker. The wheel has no mandatory package dependencies.

```sh
python3 -I -B tools/click-option-contract/check.py \
  --wheel /approved/wheels/click-8.5.1-py3-none-any.whl <<'JSON'
{"fixture":"typed","expected":{"click_exit":0,"count":4,"mode":"wide","verbose":true,"tags":["alpha","beta"]}}
JSON
```

The fixtures `defaults`, `typed`, `explicit-off`, `lower-bound` and
`upper-bound` return the parsed option values. The fixtures `range-error`,
`integer-error`, `choice-error` and `missing-value` expect Click's usage
exit 2 and their respective name in the `diagnostic` field.

The checker's exit 0 confirms that the expected Click result matched. Its exit
1 indicates an expectation mismatch and exit 2 refuses an unsupported contract
or runtime. Run the full synthetic suite using
`scripts/probe_click_option_contract.py` and the approved wheel path.

The checker mounts only the pinned wheel and fixture worker with the system
Python runtime in a Bubblewrap namespace. The worker verifies that loopback
is the only network interface and uses Click's in-process CliRunner with fixed
argument tuples. No app discovery, user argv, shell or external sockets are
used.
