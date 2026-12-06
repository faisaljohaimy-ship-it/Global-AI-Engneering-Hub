---
name: httpx-redirect-contract-review
description: Audit whether a synthetic same-origin HTTPX redirect preserves the POST method and request body using MockTransport only.
license: MIT
---

1. Prepare one approved synthetic fixture containing `redirect_status` and `location`. Use a path or the reserved `service.example.test` and `different.example.test` origins. The expected behavior is a same-origin redirect from `/start` to `/result` that preserves `POST` and the fixed synthetic body.
2. Use the exact wheel environment from `tools/httpx-redirect-contract/requirements.lock`. Run the checker with no network and the fixture workspace read-only:

   ```sh
   "$F1_HTTPX_PYTHON" -I -B tools/httpx-redirect-contract/check.py \
     --workspace "$AUTHORIZED_FIXTURES" redirect.json
   ```

3. Report the redirect contract result and MockTransport calls. Exit 0 means the contract held, 1 means the redirect changed the required origin, path, method or body, and 2 means scope, input or runtime prevented the check. The checker never connects to a real endpoint.
