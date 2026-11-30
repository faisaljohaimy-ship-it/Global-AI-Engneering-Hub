# Reuse an existing OpenRouter credential in n8n

`integrations/n8n/openrouter-verify.workflow.json` checks whether an existing n8n
OpenRouter credential can authenticate a metadata request. It makes one fixed
`GET https://openrouter.ai/api/v1/key` and emits a small connection receipt.
It makes no generation request and performs no external write.

## Current evidence

The template is structurally checked, and its output expressions are tested
offline with valid, malformed, duplicate and denied responses. It has **not**
been imported or executed in a connected n8n instance. The target instance and
its installed n8n version have not been observed.

The template targets the following built-in node schemas:

| Node | Type | Version |
| --- | --- | --- |
| Manual Trigger | `n8n-nodes-base.manualTrigger` | 1 |
| HTTP Request | `n8n-nodes-base.httpRequest` | 4.2 |
| Edit Fields | `n8n-nodes-base.set` | 3.4 |

These versions and the `openRouterApi` predefined credential type are present in
the official n8n source inspected on 2026-12-01 at
`79a1f4a1ffc61ebf802654141e8ab3ca8da31b72`. This is source compatibility evidence;
it does not establish compatibility with an unobserved installed instance.

## Connect without exporting a key

1. Import the JSON as a new workflow in the intended n8n workspace. Keep it
   inactive and preserve the existing production workflow.
2. In **Verify existing OpenRouter credential**, select **Predefined Credential
   Type → OpenRouter**, then select the existing saved credential. Do not copy
   the API key into the workflow or create a duplicate credential.
3. Confirm that the installed instance supports the node versions above, that
   redirects and retries remain disabled, and that execution-data saving remains
   disabled. Resolve a missing credential type through the instance's supported
   built-in node version; do not substitute an embedded Authorization header.
4. Click **Execute workflow** once. Inspect only **Sanitized connection receipt**.
   Keep the exported shareable copy free of credential names and IDs.

The manual trigger supplies `{}`. A valid HTTP 200 metadata response yields:

```json
{
  "provider": "openrouter",
  "check": "authenticated-key-metadata",
  "status": "verified",
  "inference_verified": false
}
```

Denied, redirected, malformed or error responses yield the same four fields
with `"status": "failed"`. A failed receipt must stop this check; it does not
authorize a second account, a different provider or a generation request.
Import, missing-node or missing-credential errors can stop execution before the
HTTP node produces an item. No receipt then exists; the connection remains
unverified rather than being inferred from the saved workflow.
A valid metadata response proves credential authentication only. It does not
verify model availability, budget, generation, project readiness, or a native
coding-agent connection.

## Boundaries

- The endpoint is fixed, the request timeout is 10 seconds, and the workflow
  timeout is 20 seconds. Redirects and automatic retries are disabled.
- Non-2xx responses and node errors go directly to the final sanitizer. They
  cannot trigger model calls or alternate endpoints.
- The HTTP node is configured to execute once even if an upstream item is accidentally
  duplicated. Repeated manual executions remain repeated read-only checks;
  there is no claim of durable deduplication or exactly-once execution.
- The final node emits only four allowlisted fields. It omits labels, IDs,
  balances, headers, raw responses and error details. The HTTP node necessarily
  handles metadata transiently. Workflow settings disable saved manual,
  successful, failed and in-progress execution data; instance-level logs or
  administrative retention remain outside the template's control.
- The public JSON contains no credential binding. Bind an existing credential
  only within the user's intended n8n instance. No account secret is exported.

## Reproduce validation

From the hub checkout:

```sh
python3 -m unittest discover -s tests -p test_openrouter_workflow.py -v
```

The tests use local Node.js to evaluate the exact saved Edit Fields expression.
They do not start n8n or call OpenRouter. In a disposable compatible n8n
instance, import a copy without production credentials, replace the HTTP node
with pinned synthetic data, and check the final node with HTTP 200 metadata,
HTTP 401, HTTP 429, malformed bodies and a duplicate item. Then bind the
existing credential in the intended instance and run the single metadata check
to obtain separate live evidence. Do not reset an existing n8n database for QA.

## Primary references

- [OpenRouter credential and its metadata test](https://github.com/n8n-io/n8n/blob/79a1f4a1ffc61ebf802654141e8ab3ca8da31b72/packages/%40n8n/nodes-langchain/credentials/OpenRouterApi.credentials.ts)
- [HTTP Request versions](https://github.com/n8n-io/n8n/blob/79a1f4a1ffc61ebf802654141e8ab3ca8da31b72/packages/nodes-base/nodes/HttpRequest/HttpRequest.node.ts)
- [HTTP Request options](https://github.com/n8n-io/n8n/blob/79a1f4a1ffc61ebf802654141e8ab3ca8da31b72/packages/nodes-base/nodes/HttpRequest/V3/Description.ts)
- [Edit Fields versions](https://github.com/n8n-io/n8n/blob/79a1f4a1ffc61ebf802654141e8ab3ca8da31b72/packages/nodes-base/nodes/Set/Set.node.ts)
- [OpenRouter key metadata endpoint](https://openrouter.ai/docs/api_reference/limits)
