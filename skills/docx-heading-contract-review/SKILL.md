---
name: docx-heading-contract-review
description: Verify semantic heading order and an internal primary header relationship in a generated synthetic DOCX.
license: MIT
---

1. Use a synthetic fixture with up to ten paragraphs. Set each `level` to 0 for body text or 1 through 3 for a semantic heading. Supply the expected ordered heading levels and header presence.
2. Follow the [pinned DOCX contract](../../tools/docx-structure-contract/README.md) to run the local isolated verifier.

   ```sh
   python3 -I -B tools/docx-structure-contract/check.py --workspace "$AUTHORIZED_FIXTURES" \
     --fixture headings.json --wheelhouse "$F1_DOCX_WHEELHOUSE"
   ```

3. Report whether the heading sequence and primary header relationship matched the expectation. Preserve authorized input and treat outside files separately.
