# jq request lifecycle review

The adapter uses the official [jq 1.8.2 Linux x86-64 build](https://github.com/jqlang/jq/releases/tag/jq-1.8.2).
jq is by Stephen Dolan and contributors and is available under the
[MIT license](https://github.com/jqlang/jq/blob/34f7186b86743a083a589741b6cea95293524108/COPYING).
F1 obtains the executable privately and verifies SHA-256
`b1c22172dd303f3be49e935aa56aa48a8b7a46e0bc838b4997d3bb451495870f`.

The Python adapter reads one authorized event file (up to 256 KiB and
1,000 events). It passes only validated request IDs, event names and line
numbers to a fixed jq expression. The bubblewrap sandbox mounts just the
reviewed executable, devices and private temporary storage. The receipt
qualifies this offline lifecycle assertion independently of the publisher.
