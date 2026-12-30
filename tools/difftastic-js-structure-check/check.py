"""Compare one authorized synthetic JavaScript pair with pinned Difftastic."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryFile


VERSION = "0.72.0"
REVISION = "6201bc988aba1f5fc49cd0799461fba2aed5e0cf"
BINARY_BYTES = 91_037_040
BINARY_SHA256 = "bfdc094b9ec7e858bb7d314f9f1b56b9e828ff3025e4cd801fdd52d3b30bff5a"
SOURCE_LIMIT = 4096
REPORT_LIMIT = 512 * 1024
READ_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
PARSER_REFERENCE = b"const f1_fixture_reference = 0;\n"


def fixture_pair(workspace):
    directory = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        sources = []
        for name in ("before.js", "after.js"):
            with os.fdopen(os.open(name, READ_FILE, dir_fd=directory), "rb") as stream:
                metadata = os.fstat(stream.fileno())
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    raise ValueError("select independently stored regular JavaScript fixtures")
                data = stream.read(SOURCE_LIMIT + 1)
            if not 1 <= len(data) <= SOURCE_LIMIT:
                raise ValueError("each JavaScript fixture must contain 1 to 4096 bytes")
            data.decode("utf-8")
            if b"\0" in data:
                raise ValueError("JavaScript fixtures must be UTF-8 without NUL bytes")
            sources.append(data)
    finally:
        os.close(directory)
    return sources


def copy_binary(binary, payload):
    digest = sha256()
    with os.fdopen(os.open(binary, READ_FILE), "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != BINARY_BYTES:
            raise ValueError("unexpected static Linux amd64 Difftastic release size")
        remaining = BINARY_BYTES
        while remaining:
            data = stream.read(min(remaining, 1024 * 1024))
            if not data:
                raise ValueError("Difftastic changed during the verified copy")
            digest.update(data)
            payload.write(data)
            remaining -= len(data)
        if stream.read(1) or digest.hexdigest() != BINARY_SHA256:
            raise ValueError("Difftastic does not match the reviewed archive member")
    payload.seek(0)


def stage(stack, contents):
    stream = stack.enter_context(TemporaryFile())
    stream.write(contents)
    stream.seek(0)
    return stream.fileno()


def native_diff(binary, before, after):
    with ExitStack() as stack:
        artifact = stack.enter_context(TemporaryFile())
        copy_binary(binary, artifact)
        left, right = (stage(stack, data) for data in (before, after))
        output = stack.enter_context(TemporaryFile())
        result = subprocess.run(
            ["/usr/bin/prlimit", "--cpu=6:6", "--as=1073741824:1073741824", "--fsize=134217728:134217728",
             "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
             "--perms", "0555", "--ro-bind-data", str(artifact.fileno()), "/tool/difft",
             "--perms", "0444", "--ro-bind-data", str(left), "/input/before.js",
             "--perms", "0444", "--ro-bind-data", str(right), "/input/after.js",
             "--remount-ro", "/", "--chdir", "/", "--setenv", "HOME", "/nonexistent",
             "--setenv", "DFT_UNSTABLE", "yes", "--setenv", "RAYON_NUM_THREADS", "1", "--",
             "/tool/difft", "--display", "json", "--color", "never", "--exit-code", "--parse-error-limit", "0",
             "--byte-limit", "8192", "--graph-limit", "50000", "--override", "*.js:JavaScript", "--",
             "/input/before.js", "/input/after.js"],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, timeout=10,
            pass_fds=(artifact.fileno(), left, right), check=False, env={"PATH": "/usr/bin:/bin"},
        )
        output.seek(0)
        data = output.read(REPORT_LIMIT + 1)
    if result.returncode not in (0, 1) or not 1 <= len(data) <= REPORT_LIMIT:
        raise ValueError("the isolated Difftastic comparison did not produce a bounded report")
    return data, result.returncode


def structural_result(data, exit_code):
    try:
        report = json.loads(data)
        if report["path"] != "/input/after.js":
            raise ValueError
        language = report["language"]
        if language != "JavaScript":
            return None
        if report["status"] != ("changed" if exit_code else "unchanged"):
            raise ValueError
        chunks = report.get("chunks", [])
        if not isinstance(chunks, list) or bool(chunks) != bool(exit_code):
            raise ValueError
        locations = {"lhs": set(), "rhs": set()}
        for chunk in chunks:
            if not isinstance(chunk, list) or not chunk:
                raise ValueError
            for row in chunk:
                for key in locations:
                    if key in row and row[key]["changes"]:
                        line = row[key]["line_number"]
                        if type(line) is not int or not 0 <= line < SOURCE_LIMIT:
                            raise ValueError
                        locations[key].add(line + 1)
        return {
            "changed_chunks": len(chunks), "before_lines": sorted(locations["lhs"]),
            "after_lines": sorted(locations["rhs"]),
        }
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise ValueError("Difftastic returned an inconsistent structural report") from error


def with_terminal_lf(data):
    return data if data.endswith(b"\n") else data + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--difft", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    args = parser.parse_args()
    try:
        before, after = fixture_pair(args.workspace)
        same_bytes = before == after
        # Difftastic adds a final LF before its fast equality check. Validate
        # a canonical-equal pair against a known, distinct parser reference.
        same_for_parser = with_terminal_lf(before) == with_terminal_lf(after)
        comparison = PARSER_REFERENCE if same_for_parser else after
        data, measured_code = native_diff(args.difft, before, comparison)
        details = structural_result(data, measured_code)
        if details is None:
            raise ValueError("Difftastic fell back to line comparison for the JavaScript fixture")
    except (OSError, subprocess.TimeoutExpired):
        code, report = 2, {"status": "refused", "reason": "scoped JavaScript fixtures or isolated runtime unavailable"}
    except UnicodeDecodeError:
        code, report = 2, {"status": "refused", "reason": "JavaScript fixtures must be UTF-8 without NUL bytes"}
    except ValueError as error:
        code, report = 2, {"status": "refused", "reason": str(error)}
    else:
        code = 0 if same_for_parser else measured_code
        if same_for_parser:
            status = "identical" if same_bytes else "no-syntax-difference-reported"
            details = {"changed_chunks": 0, "before_lines": [], "after_lines": []}
        else:
            status = "structural-change" if code else "no-syntax-difference-reported"
        report = {"status": status, "language": "JavaScript", "version": VERSION, "revision": REVISION, **details}
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
