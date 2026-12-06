# Hyperfine fixed benchmark

Check whether Hyperfine produced the expected number of measurements for a fixed local workload. Supply one authorized synthetic JSON fixture of up to 512 bytes directly under the approved root. Both counts must be integers between 2 and 6.

```json
{"runs":3,"expected_runs":3}
```

The checker uses the exact pinned GNU `wc` to count the bytes of a generated 4096-byte file. Hyperfine runs it directly, with no shell or warmup. The workload, arguments, export path and environment are fixed. The only writable mount is a private transient results directory. Bubblewrap provides a fresh network namespace and blocks access to the host workspace and home from the benchmark. The checker verifies the native version, finite wall-clock samples and successful child exits. Its result reports sample counts. Timing values depend on the host and no timing threshold is applied.

The [Hyperfine v2.0.0 release](https://github.com/sharkdp/hyperfine/releases/tag/v2.0.0) publishes the [Linux x86-64 static archive](https://github.com/sharkdp/hyperfine/releases/download/v2.0.0/hyperfine-v2.0.0-x86_64-unknown-linux-musl.tar.gz). Verify archive SHA-256 `38e59087bd65520930a13cf513d8a493b7043741e8ad62349a8a9929eb61bc5c` before extracting the single `hyperfine-v2.0.0-x86_64-unknown-linux-musl/hyperfine` member. The executable SHA-256 is `eaec69afd9cf7edb2ff1f84af0e8f2d47903f2f956301cd42a80b66a3f629296`. The adapter verifies the executable, the Debian `wc` binary, its loader and libc before copying them into the child.

Hyperfine is by David Peter and contributors, licensed under MIT or Apache-2.0. The release tag resolves to [source revision `b33755fe1fca8bcc1f182c773ca3ab040bfe517d`](https://github.com/sharkdp/hyperfine/tree/b33755fe1fca8bcc1f182c773ca3ab040bfe517d). The checker uses the host's reviewed Debian GNU Coreutils `wc` and glibc files with exact content digests.

```sh
python3 -I -S -B tools/hyperfine-fixed-benchmark/check.py --hyperfine "$F1_HYPERFINE" --workspace "$AUTHORIZED_FIXTURES" fixture.json
python3 -I -S -B scripts/probe_hyperfine_fixed_benchmark.py "$F1_HYPERFINE"
```

Exit 0 matches the expected sample count, exit 1 reports a count mismatch, and exit 2 means input or execution was refused.
