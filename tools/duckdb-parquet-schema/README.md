# DuckDB Parquet schema review

This adapter uses the official [DuckDB Python 2.0.1 wheel](https://pypi.org/project/duckdb/2.0.1/)
with the published [engine release](https://github.com/duckdb/duckdb/releases/tag/v2.0.1).
The Stichting DuckDB Foundation distributes DuckDB under the
[MIT license](https://github.com/duckdb/duckdb-python/blob/de8eed775826e6c515af3656a6a88e00559a903b/LICENSE).
The wheel has no mandatory Python dependencies.

- CPython 3.12 ABI3, Linux x86-64 wheel SHA-256 `39ffeb136abed770a496e5592a464f18a07b1543e7ddb1ff6453215e179f1647`
- `_duckdb.abi3.so` wheel member SHA-256 `df8f5e3fc55cc374b87156d8780062385ee832c4122a457860d29e2a927b232f`

Verify the wheel before extracting the module or installing the exact
`requirements.lock` into a private CPython 3.12+ runtime. The adapter binds
only that native module, its worker, and one authorized Parquet file, without
mounting the project directory. Bubblewrap removes network access. DuckDB
uses an in-memory connection with one file allowlisted, external access and
extension autoload/installation disabled, and configuration locked.

The fixed parameterized `DESCRIBE` statement reads the schema with the bundled
Parquet reader. Data files up to 32 MiB with an ordinary `PAR1` footer and contracts
up to 32 KiB are supported. The runtime qualification covers this read-only
metadata query on synthetic files.
