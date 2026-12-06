# Offline OpenTofu HCL formatting

This adapter checks one approved synthetic `.tf` fixture against OpenTofu's canonical HCL rendering. It opens only a relative workspace file through directory descriptors and limits the input to 32 KiB. The child receives that text on stdin and runs only `tofu fmt -check -no-color -write=false -list=false -` with a fresh, read-only mount namespace, an empty working directory and a private network namespace. It mounts only the verified, statically linked executable and uses an eight-second timeout. The result includes a status, version and input digest.

Use [the official OpenTofu 1.13.11 Linux x86-64 ZIP](https://github.com/opentofu/opentofu/releases/download/v1.13.11/tofu_1.13.11_linux_amd64.zip) from upstream commit `6658f545663281227105d6de888dacedc2010bd2` (MPL-2.0). Download its accompanying [checksum file](https://github.com/opentofu/opentofu/releases/download/v1.13.11/tofu_1.13.11_SHA256SUMS), [signature](https://github.com/opentofu/opentofu/releases/download/v1.13.11/tofu_1.13.11_SHA256SUMS.gpgsig), and [public release key](https://get.opentofu.org/opentofu.asc). Verify the signed checksum file with the publisher fingerprint pinned in its installer, `E3E6E43D84CB852EADB0051D0C0AF313E5FD9F80`. The expected archive digest is `3bbd03884e96daa05e11c94ae3d785ba4506d945993c636868eb9b847e3298ba`. Extract `tofu` into a private runtime directory. Its SHA-256 must be `932936976b1de05f122dd3ead932364280a1078d0cc960345646d3656c9251a6`.

```sh
python3 -I -B tools/opentofu-format-check/check.py --runtime RUNTIME --workspace WORKSPACE --fixture RELATIVE.tf
python3 -I -B scripts/probe_opentofu_format_check.py RUNTIME
```

Exit 0 means canonical formatting. Exit 1 identifies formatting drift or invalid HCL. Exit 2 identifies an unavailable test. The probe uses isolated input, including an unevaluated HCL expression whose referenced file is absent. Provider setup, planning and application stay outside this qualification.
