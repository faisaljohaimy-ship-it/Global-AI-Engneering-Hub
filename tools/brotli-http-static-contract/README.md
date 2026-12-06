# HTTP Brotli static asset contract

Verify how a small synthetic CSS asset is represented for a given `Accept-Encoding` header. The checker builds a local response record and checks status, `Vary: Accept-Encoding`, `Content-Length`, encoded and decoded digests, and the response body budget.

```json
{"accept_encoding":"gzip, br;q=1","expected":{"status":200,"encoding":"br"},"body_budget":256}
```

The authorized relative JSON fixture can be up to 1024 bytes. Pass JSON `null` for an absent header or an empty string for a client requesting no transformation. The bounded header grammar accepts up to eight short ASCII coding names with optional q-values and a wildcard. An explicit zero excludes a coding. Identity is the fallback when acceptable. If explicit `br` and `identity` have equal nonzero weights, this checker prefers Brotli. The two supported representations are Brotli and identity. A request that permits neither yields a 406 response record without a CSS body.

The Brotli encoder uses a fixed quality and window and decodes only the bytes produced by that invocation. Identity omits `Content-Encoding`. Both successful responses record the built-in CSS digest. The tool opens no socket and reads no caller-provided CSS or compressed bytes.

Install the hash-pinned wheel from the approved local wheelhouse into a clean Python 3.13 virtual environment. Mount the runtime and fixture workspace read-only with networking disabled.

```sh
$REVIEWED_PYTHON -I -B tools/brotli-http-static-contract/check.py WORKSPACE FIXTURE_JSON
$REVIEWED_PYTHON -I -B scripts/probe_brotli_http_static_contract.py
```

Exit 0 confirms the requested contract. Exit 1 reports an unexpected representation, status, or byte budget. Exit 2 refuses unsupported input or unavailable reviewed execution.

Google Brotli 1.2.1 is released under MIT. [Pinned source and license](https://github.com/google/brotli/tree/db24a98aed38a16de78cc05ca15cdd8dc2a0d92d) · [Accept-Encoding in RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#name-accept-encoding) · [Brotli format in RFC 7932](https://www.rfc-editor.org/rfc/rfc7932.html)
