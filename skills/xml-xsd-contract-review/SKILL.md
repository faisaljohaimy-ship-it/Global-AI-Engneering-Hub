---
name: xml-xsd-contract-review
description: Check one trusted local XML document against a standalone XSD 1.0 without resolving external XML resources.
license: MIT
---

1. Confirm the XML and XSD files are trusted, authorized workspace inputs and at most 64 KiB each. Use UTF-8, no DOCTYPE, no schema imports or includes, and no instance-level schema hints or XInclude.
2. Verify the pinned lxml wheel and embedded-library notes. In a read-only, no-network sandbox with a ten-second limit, run the reviewed Python with -I -B on tools/xml-xsd-contract/check.py WORKSPACE SCHEMA DOCUMENT.
3. Report each validation rule and line without reproducing XML values. Exit 0 satisfies the schema, exit 1 reports a schema mismatch, and exit 2 means invalid syntax, scope or runtime. The validator provides no schema discovery and does not process DTDs, XSLT or untrusted remote files.
