"""Compare source strings only using the isolated isort API."""

import ast
from hashlib import sha256
from itertools import zip_longest
import json
from pathlib import Path
import re
import sys


SECTIONS = ("FUTURE", "STDLIB", "THIRDPARTY", "GAIESDK", "FIRSTPARTY", "LOCALFOLDER")


def evaluate(code):
    if re.search(r"isort\s*:", code, re.IGNORECASE):
        raise ValueError("fixture contains isort control text")
    ast.parse(code)
    sys.path[:0] = ["/input/isort-9.0.2-py3-none-any.whl", "/input/mypy_extensions-1.1.0-py3-none-any.whl"]
    from isort import Config, __version__, api

    if __version__ != "9.0.2":
        raise RuntimeError("unexpected isort version in pinned worker")
    config = Config(
        profile="black", py_version="313", sections=SECTIONS, known_gaiesdk=("gaie_fixture_sdk",),
        known_first_party=("fixture_app",), known_third_party=("foreign_fixture",), src_paths=(),
    )
    formatted = api.sort_code_string(code, extension="py", config=config)
    first_difference = next(
        (number for number, (before, after) in enumerate(
            zip_longest(code.splitlines(keepends=True), formatted.splitlines(keepends=True)), 1
        ) if before != after),
        None,
    )
    matched = code == formatted
    report = {"version": __version__, "profile": "black-with-gaie-sdk-section",
              "sections": SECTIONS, "matched": matched, "first_drift_line": first_difference,
              "canonical_sha256": sha256(formatted.encode("utf-8")).hexdigest()}
    print(json.dumps(report, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    try:
        result = evaluate(Path("/input/fixture.py").read_bytes().decode("utf-8"))
    except (SyntaxError, ValueError, RecursionError):
        raise SystemExit(2) from None
    raise SystemExit(result)
