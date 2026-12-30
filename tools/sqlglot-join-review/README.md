# SQLGlot join review

The adapter uses the [official SQLGlot 30.38.0 PyPI wheel](https://pypi.org/project/sqlglot/30.38.0/).
Toby Mao and contributors distribute SQLGlot under the
[MIT license](https://github.com/tobymao/sqlglot/blob/647920df8d0d0529a05e8b0d308c89bca743a9f7/LICENSE).

- Wheel SHA-256 `14821a4d618c2882fee96dd10cf96ec04b6a6acc34eba01ed83292a06b47feb1`
- Reviewed source revision `647920df8d0d0529a05e8b0d308c89bca743a9f7`

The pure Python wheel has no mandatory runtime dependencies. The adapter loads
the verified wheel read-only in a network-isolated bubblewrap process and
passes one authorized PostgreSQL SELECT file to the parser on standard input.
The parser checks the abstract syntax tree for explicit ON or USING clauses.
The bounded check creates no database connection and executes no SQL.
