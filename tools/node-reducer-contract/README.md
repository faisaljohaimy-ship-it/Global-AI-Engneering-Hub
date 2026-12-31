# JavaScript reducer contract gate

The gate uses the [Node.js 24.23.0](https://github.com/nodejs/node/releases/tag/v24.23.0) built-in `node:test` runner. Node.js contributors publish the source under MIT and provide notices for bundled components. The signed upstream source commit is `77ab945455a12bfcef0b1dc6c4a0b1dc6c76cee5`. Keep the publisher notices with the installed runtime.

Use the official [Linux x64 archive](https://nodejs.org/dist/v24.23.0/node-v24.23.0-linux-x64.tar.xz). The archive SHA-256 from the publisher is `2fc22187ff0f84142061112bb34fa8e1f5161172f0735b8aa98ba45917fa2369`. Extract `bin/node` to a private runtime after verifying the archive. The tool checks the binary SHA-256 `20cde0b1c49e2e26eb1807a4db216f18b015dd4c94e7a04fcab6b1bbaed35ec7`. No npm or test plugins are needed.

```sh
python3 tools/node-reducer-contract/check.py \
  --binary "$NODE" --workspace "$WORKSPACE" --module reducer.mjs --cases cases.json
python3 scripts/probe_javascript_reducer_contract.py "$NODE"
```

Review the module before execution. Use a standalone synchronous ESM default export and up to 32 JSON vectors. Each vector has exactly three fields named `state`, `action`, and `expected`. The module and vector file are each limited to 64 KiB. Vectors require unique object keys, finite numbers, safely representable integers, and decimal values that round-trip through JavaScript numbers. The Bubblewrap process sees the fixed test driver, copies of those two files, and the runtime dependencies. It cannot reach the local project, private configuration, or the network. Exit 0 means all tests passed, exit 1 means at least one test failed, and exit 2 means the review could not be run. The check reports test counts without emitting fixture contents.
