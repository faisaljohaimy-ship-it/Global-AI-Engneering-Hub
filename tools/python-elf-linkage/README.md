# Static ELF linkage check

[PyELFTools 0.33](https://github.com/eliben/pyelftools/tree/52ce435186022bd6b32012a998931fe86c985ec8) is public-domain software from Eli Bendersky and contributors. Its bundled Construct parser is MIT-licensed. The reviewed PyPI wheel has no declared runtime dependencies. The private environment uses the hash in `requirements.lock` and needs no package downloads during an audit.

The verifier reads one ELF executable or shared object of up to 16 MiB and compares its machine, dynamic library names and RPATH/RUNPATH entries with explicit expectations. It reports the interpreter field for inspection. No binary is executed or resolved against the local dynamic loader.

Run the synthetic acceptance check using the reviewed Python environment in a no-network sandbox with a read-only checkout and one writable temporary directory:

```sh
"$F1_ELF_PYTHON" -I -B scripts/probe_elf_build_linkage.py --cc /usr/bin/cc
```

The probe compiles two synthetic Linux x86-64 executables. An execution canary verifies that the audit did not start either binary.
