# HTTP/2 stream contract

This Linux fixture uses official h2 4.4.1, hpack 4.2.0 and hyperframe 6.1.0,
all MIT licensed. Use the three wheels pinned in the checker and its reviewed
CPython 3.13 executable.

The synthetic client sends two requests on streams 1 and 3. The synthetic
server replies on stream 3 first. Both process actual HTTP/2 bytes in memory.
The shared Governor enforces a strict read-only environment with no network
or sockets. The text authority in the specification is a fixture label.

Pass a JSON object with one `expected` list on standard input. Each of its
two rows specifies the integer `stream_id`, integer `status`, and lowercase
hexadecimal `body_sha256`. The bodies of streams 1 and 3 are the UTF-8 text
`alpha` and `BETA!`. Exit 0 means a match, 1 means a result differed, and
2 means input or the reviewed runtime was refused.

Run the isolated examples with
`/usr/bin/python3.13 -I -B scripts/probe_http2_stream_contract.py /approved/wheel-directory`.
The acceptance scope covers stream identity, closure order, and distinct
synthetic body digests. Both observed responses have status 200.
