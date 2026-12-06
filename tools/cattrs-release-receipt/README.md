# Synthetic release receipt validation

Supply an explicit JSON fixture and the three reviewed wheels from `requirements.lock`. The checker does not install packages.

```sh
python3 -B tools/cattrs-release-receipt/check.py --input /path/to/fixture.json --wheels /path/to/reviewed-wheels
```

The root fields are `version`, `sha` and `checks`. Each check has a slug `name`, a `status` of `passed`, `failed` or `pending`, and `attempts` from 0 to 99. The version and attempt fields also accept bounded ASCII integer strings. The program rejects extra fields, duplicate keys or names, and mismatched types.

Verdicts include counts and digests. The Governor runs the converter in a read-only sandbox without a network. Use synthetic receipts. A valid shape grants no release authority and authenticates no claim in the receipt.

Run `python3 -B scripts/probe_cattrs_release_receipt.py --wheels /path/to/reviewed-wheels` to repeat the synthetic cases and bind the result to the exact checked files.
