"""Check the metadata of bounded, synthetic Debian binary package fixtures."""

import argparse
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile


TOOL = Path(__file__).resolve().parents[1] / "tools/debian-binary-package-contract/check.py"
CONTROL = b"Package: sample-widget\nVersion: 1.0-1\nArchitecture: all\nDescription: Synthetic fixture\n"


def member(name, content):
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(content):<10}`\n".encode("ascii")
    return header + content + (b"\n" if len(content) % 2 else b"")


def build_package(control_document=CONTROL):
    control = io.BytesIO()
    with tarfile.open(fileobj=control, mode="w", format=tarfile.USTAR_FORMAT) as bundle:
        entry = tarfile.TarInfo("./control")
        entry.size = len(control_document)
        bundle.addfile(entry, io.BytesIO(control_document))
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT):
        pass
    return (b"!<arch>\n" + member("debian-binary", b"2.0\n")
            + member("control.tar.gz", gzip.compress(control.getvalue(), mtime=0))
            + member("data.tar", data.getvalue()))


def run(workspace, runtime, filename="sample.deb", version="1.0-1"):
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(TOOL), "--workspace", str(workspace), "--runtime", str(runtime),
         "--package", "sample-widget", "--version", version, "--architecture", "all", filename],
        capture_output=True, text=True, check=False, timeout=15,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else process.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="f1-deb-fixtures-") as directory:
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        fixture = workspace / "sample.deb"
        fixture.write_bytes(build_package())
        good, actual = run(workspace, args.runtime)
        if good != 0 or actual["observed"] != {"Package": "sample-widget", "Version": "1.0-1", "Architecture": "all"}:
            raise SystemExit(f"The expected Debian metadata was not read: {actual}")
        mismatch, wrong = run(workspace, args.runtime, version="2.0-1")
        if mismatch != 1 or wrong["matched"]:
            raise SystemExit(f"A different version was accepted: {wrong}")
        fixture.write_bytes(build_package(CONTROL + b"pAckage: different-widget\n"))
        duplicate, result = run(workspace, args.runtime)
        if duplicate != 2 or "Repeated binary control field" not in result:
            raise SystemExit(f"A case-variant duplicate field was accepted: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"Package:", b"package:")
                                          .replace(b"Version:", b"version:")
                                          .replace(b"Architecture:", b"architecture:")))
        lowercase, result = run(workspace, args.runtime)
        if lowercase != 0 or result["observed"] != actual["observed"]:
            raise SystemExit(f"Lowercase required fields did not retain canonical result labels: {result}")
        fixture.write_bytes(build_package(CONTROL + b"X-Fixture: one\nx-fixture: two\n"))
        unknown_duplicate, result = run(workspace, args.runtime)
        if unknown_duplicate != 2 or "Repeated binary control field" not in result:
            raise SystemExit(f"A case-variant duplicate extension field was accepted: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"Version: 1.0-1\n", b"Version: 1.0-1\n additional\n")))
        continued_version, result = run(workspace, args.runtime)
        if continued_version != 2 or "must be single-line fields" not in result:
            raise SystemExit(f"A continued Version field was accepted: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"Architecture: all\nDescription: Synthetic fixture\n",
                                                           b"Description: Synthetic fixture\n public description\n"
                                                           b"Architecture: all\n")))
        description_continuation, result = run(workspace, args.runtime)
        if description_continuation != 0 or result["observed"] != actual["observed"]:
            raise SystemExit(f"An ordinary Description continuation was refused: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"\nVersion:", b"\n\nVersion:")))
        split_stanza, result = run(workspace, args.runtime)
        if split_stanza != 2 or "one control paragraph" not in result:
            raise SystemExit(f"Fields from two control paragraphs were accepted: {result}")
        fixture.write_bytes(build_package(CONTROL + b" Description continuation.\n .\n More text.\n\n \t\n"))
        trailing_space, result = run(workspace, args.runtime)
        if trailing_space != 0:
            raise SystemExit(f"Valid continuation and trailing blank lines were refused: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"\n", b"\r\n")))
        crlf, result = run(workspace, args.runtime)
        if crlf != 0:
            raise SystemExit(f"A consistently CRLF control paragraph was refused: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"\nVersion:", b"\xc2\x85Version:")))
        unicode_separator, result = run(workspace, args.runtime)
        if unicode_separator != 2:
            raise SystemExit(f"A Unicode line separator was interpreted as an LF: {result}")
        fixture.write_bytes(build_package(CONTROL.replace(b"\nVersion:", b"\r\nVersion:")))
        mixed_endings, result = run(workspace, args.runtime)
        if mixed_endings != 2 or "consistently LF or CRLF" not in result:
            raise SystemExit(f"Mixed control line endings were accepted: {result}")
        fixture.write_bytes(build_package(CONTROL + b"\n# A source-only comment is not binary metadata.\n"))
        extra_comment, result = run(workspace, args.runtime)
        if extra_comment != 2:
            raise SystemExit(f"A comment outside the binary control paragraph was accepted: {result}")
        fixture.write_bytes(b"synthetic file that is not a Debian binary package")
        invalid, error = run(workspace, args.runtime)
        if invalid != 2 or "standard Debian binary package" not in error:
            raise SystemExit(f"Invalid archive was accepted: {error}")
        outside, blocked = run(workspace, args.runtime, "../outside.deb")
        if outside != 2 or "approved workspace" not in blocked or sorted(p.name for p in workspace.iterdir()) != ["sample.deb"]:
            raise SystemExit(f"Archive scope was not enforced: {blocked}")
        print(json.dumps({"status": "passed", "valid": {"exit": good, **actual}, "metadata_mismatch": mismatch,
                          "invalid_package": invalid, "outside_workspace": outside, "files_extracted": 0,
                          "split_control_paragraph": split_stanza, "valid_trailing_whitespace": trailing_space,
                          "valid_crlf": crlf, "unicode_line_separator": unicode_separator,
                          "mixed_line_endings": mixed_endings, "trailing_comment": extra_comment,
                          "duplicate_case_variant": duplicate, "valid_lowercase_fields": lowercase,
                          "duplicate_extension_case_variant": unknown_duplicate,
                          "continued_version": continued_version, "valid_description_continuation": description_continuation}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
