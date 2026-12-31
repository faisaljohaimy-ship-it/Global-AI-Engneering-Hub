# Mock-only HTTPX redirect contract

The check uses [HTTPX 0.29.0](https://github.com/encode/httpx/releases/tag/0.29.0) at verified publisher commit `c894c553dbbc6ecc25843d9ea8159a1e826f01d3` under [BSD-3-Clause](https://github.com/encode/httpx/blob/c894c553dbbc6ecc25843d9ea8159a1e826f01d3/LICENSE.md). The seven exact wheel hashes are in `requirements.lock`. They were compared against the PyPI publication metadata before a private offline install and `pip check`. Keep each package's license notice with its distribution.

The adapter constructs one HTTPX client with `MockTransport` and `trust_env=False`. It inspects the prepared redirect target before dispatch. The expected redirect stays on the reserved fixture origin and preserves the POST method and body. Only the fixed synthetic paths and fixture hosts are accepted. No real HTTP transport, proxy configuration, credentials, cookies, or endpoint connection is used for the check.

Run the isolated synthetic fixture probe with the reviewed Python environment:

```sh
"$F1_HTTPX_PYTHON" -I -B scripts/probe_httpx_redirect_contract.py
```

The probe exercises a preserving 307 and an actual 303 conversion to GET. It also verifies that cross-host and cross-port redirects are stopped before a second mock dispatch. This tests client redirect behavior without an HTTP server or browser.
