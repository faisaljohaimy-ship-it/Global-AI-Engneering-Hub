# Wasmtime i32 addition contract

The input is a synthetic JSON description with signed i32 addends and their expected signed result. The checker constructs a fixed WebAssembly module exporting a single i32 addition, invokes that export, and compares the native result with the expectation. The addition wraps at 32 bits.

```json
{"left": 2147483647, "right": 1, "expected": -2147483648}
```

Use the exact native Wasmtime LTS executable and Debian host libraries recorded in `runtime-lock.json`. The checker verifies their digests before execution. It mounts only the verified executable, the six pinned host libraries and the generated module in a new network namespace. The generated module has zero imports, enables no WASI capability, and runs with 64 fuel units and limits of zero guest memories and zero tables.

```sh
python3 -I -B tools/wasmtime-i32-add/check.py WORKSPACE fixture.json /path/to/reviewed/wasmtime
python3 -I -B scripts/probe_wasmtime_i32_add.py /path/to/reviewed/wasmtime
```

The reviewed runtime comes from the official Wasmtime release and retains its published license. The CLI labels the typed `--invoke` interface experimental, so this fixture pins the executable version and output contract. [Wasmtime v48.0.11 release](https://github.com/bytecodealliance/wasmtime/releases/tag/v48.0.11) · [Upstream license](https://github.com/bytecodealliance/wasmtime/blob/4a166e807614dfd4fd21a7deff9b53983e1b7651/LICENSE)
