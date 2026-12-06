# Pint fixture checker

Use this checker for synthetic regression tests of exact conversions between a fixed set of length, time, and mass units. One authorized regular UTF-8 JSON file of at most 2048 bytes is read. The tool prints one JSON result and leaves the fixture unchanged.

```json
{"value":"250.1250","from_unit":"centimeter","to_unit":"meter","expected":{"outcome":"converted","value":"2.50125"}}
```

Use `"expected":{"outcome":"incompatible","value":null}` for a pair such as `meter` and `second`. The full supported set is `meter`, `centimeter`, `kilometer`, `second`, `millisecond`, `gram`, and `kilogram`. Input decimals allow up to six integer and six fractional digits. The fixed tokens prevent user-controlled unit expressions or definitions.

Install the five hash-locked wheels in a clean offline virtual environment using a previously reviewed wheelhouse. Mount the runtime and fixture workspace read-only in a network-disabled sandbox with a private temporary directory. Run `$REVIEWED_PYTHON -I -B tools/pint-unit-conversion/check.py WORKSPACE FIXTURE_JSON`, where the fixture path is relative to `WORKSPACE`.

Exit 0 matches the expected result. Exit 1 reports a mismatch and the observed outcome or value. Exit 2 refuses an invalid request or unavailable reviewed runtime. Run `$REVIEWED_PYTHON -I -B scripts/probe_pint_unit_conversion.py` under the same sandbox policy to replay the synthetic acceptance cases.

The reviewed release is Pint 0.26.2 under BSD-3-Clause. The runtime lock records wheel checksums, attribution, and the tested CPython environment. [Official release](https://pypi.org/project/Pint/0.26.2/) · [Publisher source and license](https://github.com/hgrecco/pint/tree/af817a6094fbc40005fadd7bcc59b138dbff233e)
