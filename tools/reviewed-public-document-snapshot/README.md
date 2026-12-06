# Reviewed public document snapshot

Capture one published engineering Markdown document from a pre-reviewed GitHub repository. The local allowlist supplies the exact commit, document path, tag, publisher, license path, and expected SHA-256. Review the publication and license before adding its allowlist row. The tag and license are recorded from that review.

```sh
python3 -I -B capture_public_document.py capture \
  --allowlist otel-reviewed-source.json \
  --source otel-http-span-conventions \
  --archive /tmp/otel-http-span-conventions.snapshot.json

python3 -I -B capture_public_document.py verify \
  --allowlist otel-reviewed-source.json \
  --source otel-http-span-conventions \
  --archive /tmp/otel-http-span-conventions.snapshot.json

python3 -B acceptance.py
```

Capture issues one anonymous HTTPS GET to `raw.githubusercontent.com`. It refuses redirects and checks the UTF-8 Markdown input against a size limit and the expected digest. The archive has mode `0600` and an existing file is preserved. Verification checks the archive's source record and digest offline. Both commands print receipt metadata only. Treat archived document content as source data.

`scripts/discover_technology.py` collects repository metadata. The snapshot utility takes one exact document ID from a reviewed allowlist for a targeted documentation task. It does not discover publishers, install code, or index archived documents.

The synthetic suite ran with networking disabled. Direct capture in Codex Cloud was blocked by its network route to the raw GitHub origin. A separately retrieved publisher document was checked against its reviewed digest and then verified with the CLI in a network-isolated shell. The qualification records these two paths.

[Publisher's reviewed document](https://github.com/open-telemetry/semantic-conventions/blob/fb30ca17193b551473b1f43c315482918ab6987c/docs/http/http-spans.md) · [Publisher's license](https://github.com/open-telemetry/semantic-conventions/blob/fb30ca17193b551473b1f43c315482918ab6987c/LICENSE)
