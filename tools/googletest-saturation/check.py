"""Compile and run the fixed GoogleTest saturating-arithmetic fixture offline."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
from tarfile import TarError, open as open_tar
from tempfile import TemporaryDirectory
from xml.etree import ElementTree


VERSION = "1.18.0"
ARCHIVE_SIZE = 894741
ARCHIVE_SHA256 = "6e3191c1455468b3fc35a417fb565c1c5071aee1b7e7f85e30cf48a98d37d8b5"
COMPILER = "/usr/bin/g++"
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def bounded_bytes(path, limit):
    with os.fdopen(os.open(path, FLAGS), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("expected a bounded regular file")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file grew past its size limit")
    return data


def read_cases(workspace, filename):
    workspace = workspace.resolve(strict=True)
    source = (workspace / filename).resolve(strict=True)
    if not source.is_relative_to(workspace) or source.suffix != ".json":
        raise ValueError("expected a workspace-local JSON file")
    cases = json.loads(bounded_bytes(source, 8192).decode("utf-8"))
    if not isinstance(cases, list) or not 1 <= len(cases) <= 32:
        raise ValueError("expected one to 32 arithmetic examples")
    if any(not isinstance(row, list) or len(row) != 3
           or any(type(value) is not int or not -(2 ** 31) <= value < 2 ** 31 for value in row)
           for row in cases):
        raise ValueError("each example needs two signed 32-bit inputs and a signed 32-bit expectation")
    return cases


def extract_source(archive, target):
    content = bounded_bytes(archive.resolve(strict=True), ARCHIVE_SIZE)
    if len(content) != ARCHIVE_SIZE or sha256(content).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("expected the reviewed GoogleTest source archive")
    with open_tar(fileobj=BytesIO(content), mode="r:gz") as bundle:
        for entry in bundle:
            parts = PurePosixPath(entry.name).parts
            if (len(parts) < 4 or parts[:2] != ("googletest-1.18.0", "googletest")
                    or parts[2] not in {"include", "src"} or entry.isdir()):
                continue
            if not entry.isfile() or ".." in parts:
                raise ValueError("unexpected member in GoogleTest source package")
            destination = target.joinpath(*parts[2:])
            destination.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(entry) as data, destination.open("xb") as out:
                out.write(data.read())


def run_suite(archive, cases):
    fixture = Path(__file__).resolve().with_name("saturation_fixture.cc")
    with TemporaryDirectory(prefix="gaie-googletest-") as temp:
        root = Path(temp)
        source = root / "googletest"
        extract_source(archive, source)
        inputs = "\n".join(" ".join(str(value) for value in row) for row in cases) + "\n"
        (root / "cases.txt").write_text(inputs, encoding="ascii")
        environment = {"HOME": temp, "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"}
        version = subprocess.run(
            [COMPILER, "-dumpfullversion"], cwd=root, env=environment, capture_output=True, text=True,
            timeout=5, check=True,
        ).stdout.strip()
        binary = root / "fixture"
        subprocess.run(
            [COMPILER, "-std=c++17", "-O0", "-pthread", "-I", source / "include", "-I", source,
             fixture, source / "src/gtest-all.cc", "-o", binary],
            cwd=root, env=environment, capture_output=True, timeout=25, check=True,
        )
        completed = subprocess.run(
            [binary, "--gtest_output=xml:report.xml"], cwd=root, env=environment,
            capture_output=True, timeout=5, check=False,
        )
        if completed.returncode not in (0, 1):
            raise ValueError("GoogleTest fixture did not complete")
        report = ElementTree.parse(root / "report.xml").getroot()
    tests = report.findall(".//testcase")
    expected = report.find(".//testcase/properties/property[@name='examples']")
    if len(tests) != 1 or expected is None or expected.get("value") != str(len(cases)):
        raise ValueError("GoogleTest results do not cover the full fixture")
    failures = len(tests[0].findall("failure"))
    if bool(failures) != bool(completed.returncode):
        raise ValueError("GoogleTest status and assertion log disagree")
    return completed.returncode, {"version": VERSION, "compiler": version, "cases": len(cases), "failed_assertions": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        code, report = run_suite(args.archive, read_cases(args.workspace, args.file))
    except (OSError, ValueError, TarError, ElementTree.ParseError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
