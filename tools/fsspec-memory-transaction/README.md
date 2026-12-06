# fsspec memory transaction visibility

Run a synthetic create-and-replace transaction in `MemoryFileSystem`. Verify that the pending creation is hidden and the previous bytes remain visible before the transaction ends. Check the visible state after commit or rollback. A second isolated instance stays empty throughout, a normal write succeeds afterwards, and the test clears its stores.

Use one UTF-8 JSON fixture of at most 2048 bytes directly below an approved workspace. Set `outcome` to `commit` or `rollback`, specify 1–16 integer bytes from 0 to 255, and set the expected create and replace observations.

```json
{"outcome":"rollback","bytes":[0,1,255],"expected":{"created":false,"replaced":false}}
```

Obtain the exact reviewed wheel using [requirements.lock](requirements.lock). Use the reviewed CPython 3.12.14 executable, Linux bubblewrap, and `prlimit`. [Official fsspec wheel](https://pypi.org/project/fsspec/2026.9.0/#files)

```sh
python3 -I -B tools/fsspec-memory-transaction/check.py --workspace "$AUTHORIZED_FIXTURES" \
  --fixture transaction.json --wheel "$F1_FSSPEC_WHEEL"
python3 -I -B scripts/probe_fsspec_memory_transaction.py --wheel "$F1_FSSPEC_WHEEL"
```

Exit 0 means the observed state matched the expected state. Exit 1 means the expected create or replace state differed. Exit 2 means the fixture, artifact, protected runtime, or memory invariant failed. The checker reports state only and keeps the fixture unchanged.

The worker uses `MemoryFileSystem(global_store=False, skip_instance_cache=True)` and applies fixed names to its two private stores. It rejects external filesystem plugin entry points before importing fsspec. The sandbox uses a separate network namespace with an empty inherited environment. The official fsspec `2026.9.0` source and BSD-3-Clause notice are pinned to `0f76baaae4a227b085b18e8469e6cc1792a95ade`. [Pinned publisher source and license](https://github.com/fsspec/filesystem_spec/blob/0f76baaae4a227b085b18e8469e6cc1792a95ade/LICENSE)
