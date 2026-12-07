# Offline JCS JSON digest

Use the [Trail of Bits rfc8785 0.1.4 wheel](https://pypi.org/project/rfc8785/0.1.4/) with SHA-256 `520d690b448ecf0703691c76e1a34a24ddcd4fc5bc41d589cb7c58ec651bcd48`. The implementation is licensed under [Apache-2.0](https://github.com/trailofbits/rfc8785.py/blob/4d9b161f6054301d98d0566e813d020fb019ee10/LICENSE). The approved executable is the Linux amd64 CPython 3.12.14 recorded in the checker.

The worker reads one UTF-8 JSON value and returns its JCS byte count and SHA-256 digest. It rejects duplicate object keys, non-finite numbers, binary64 underflow to zero, and integral numbers outside the safe integer domain. Other fractional inputs use binary64 interpretation. This profile also limits input size to 16 KiB and nesting depth to 32. The worker exits before returning a digest if it cannot represent a value within the profile.

The verified wheel is staged as read-only data and imported in a fresh Python process with a read-only filesystem and an isolated network namespace. The workspace stays outside the sandbox. UTF-16 key ordering, shortest binary64 serialization and negative zero are supplied by the pinned canonicalizer. The adapter compares a digest and returns no fixture or canonicalized byte contents.

```sh
python3 -I -B scripts/probe_jcs_json_digest.py "$F1_JCS_WHEEL"
```
