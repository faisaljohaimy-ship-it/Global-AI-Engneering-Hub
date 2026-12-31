# Standalone GitHub Actions workflow checks

Use actionlint `1.7.12` to check one approved UTF-8 workflow YAML file up to 128 KiB. The tool verifies the executable, mounts it by its open descriptor, and supplies input through stdin in a networkless Bubblewrap sandbox with an empty working directory. Both delegated linters are disabled and output contains diagnostic codes and coordinates only.

The input must contain one YAML document. A leading UTF-8 BOM and start marker are accepted. An end marker can be followed by comments or blank lines. Indented markers remain part of scalar content.

Download the official Linux amd64 archive with SHA-256 `8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8`. Extract only the regular `actionlint` member into private storage and set it to read-only executable mode, such as `0500`. The adapter expects binary SHA-256 `c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4`. Keep the vendor MIT license.

```sh
python3 -I -B scripts/probe_actionlint_workflow_validation.py /path/to/reviewed/actionlint
```

[Official release and checksum](https://github.com/rhysd/actionlint/releases/tag/v1.7.12) · [Pinned CLI source](https://github.com/rhysd/actionlint/blob/914e7df21a07ef503a81201c76d2b11c789d3fca/command.go#L130-L148) · [Upstream MIT license](https://github.com/rhysd/actionlint/blob/914e7df21a07ef503a81201c76d2b11c789d3fca/LICENSE.txt)
