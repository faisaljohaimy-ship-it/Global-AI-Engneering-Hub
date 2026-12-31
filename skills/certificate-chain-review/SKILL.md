---
name: certificate-chain-review
description: Validate one public TLS leaf certificate, its DNS hostname and optional intermediate against one explicit trusted root offline.
license: MIT
---

1. Identify the authorized public leaf and optional intermediate PEM certificates, the expected DNS hostname and a root trusted independently by the operator. Supply one certificate per file. Keep private keys outside the inputs.
2. Run the reviewed runtime described in `tools/openssl-certificate-chain/README.md` inside a read-only, no-network sandbox:

   ```sh
   python3 -I -B tools/openssl-certificate-chain/check.py --workspace "$AUTHORIZED_CERTIFICATES" \
     --runtime "$F1_OPENSSL_RUNTIME" --hostname svc.example.test --chain-root root.pem \
     --intermediate intermediate.pem leaf.pem
   ```

3. Report the verification result and trust anchor digest. Exit 0 means the chain and hostname passed, 1 means verification failed, and 2 means scope, input format or runtime prevented the check. The check uses the explicit trust root. It does not contact a server, consult revocation endpoints or use a system trust store.
