"""Replay the fixed pluggy registration and removal contract."""

import argparse
import json
from itertools import permutations
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


PYTHON = "/usr/bin/python3.13"
CHECKER = Path(__file__).resolve().parents[1] / "tools/pluggy-hook-order/check.py"
HOOKS = ["early", "ordinary", "late"]


def contract(order, remove=None, expected=None):
    return {"registration":order, "remove":remove, "expected":HOOKS if expected is None else expected}


def probe(wheel):
    results = {}

    def check(name, request, code, order=None, artifact=wheel):
        data = request if isinstance(request, bytes) else json.dumps(request).encode()
        completed = subprocess.run(
            [PYTHON, "-I", "-B", str(CHECKER), "--wheel", str(artifact)],
            input=data, capture_output=True, timeout=12, check=False,
        )
        report = json.loads(completed.stdout)
        assert completed.returncode == code, (name, completed.returncode, report)
        assert report["status"] == {0:"matched", 1:"hook-order-mismatch", 2:"refused"}[code]
        if order is not None:
            assert report["observed"] == order and report["version"] == "1.7.0"
        results[name] = {"exit":code, **report}

    for index, order in enumerate(permutations(HOOKS)):
        check(f"registration_{index}", contract(list(order)), 0, HOOKS)
    for plugin in HOOKS:
        remainder = [name for name in HOOKS if name != plugin]
        check(f"remove_{plugin}", contract(list(reversed(HOOKS)), plugin, remainder), 0, remainder)
        assert results[f"remove_{plugin}"]["before_remove"] == HOOKS
    check("empty_registry", contract([], expected=[]), 0, [])
    check("missing_expected_hooks", contract(["late"], expected=HOOKS), 1, ["late"])
    check("wrong_order", contract(HOOKS, expected=list(reversed(HOOKS))), 1, HOOKS)
    for name, document in (
        ("duplicate_registration", contract(["early", "early"])),
        ("unregistered_remove", contract(["early"], remove="late")),
        ("unapproved_plugin", contract(["fixture_extra"])),
        ("unapproved_discovery", {**contract(HOOKS), "discover":True}),
        ("invalid_implementation_name", contract([False])),
        ("malformed", b'{"registration":'),
        ("duplicate_key", b'{"registration":[],"registration":[],"remove":null,"expected":[]}'),
        ("oversized_contract", b" " * 2049),
    ):
        check(name, document, 2)
    with TemporaryDirectory(prefix="f1-hook-probe-") as temporary:
        modified = Path(temporary) / wheel.name
        modified.write_bytes(wheel.read_bytes() + b"modified")
        check("altered_wheel", contract(HOOKS), 2, artifact=modified)
        modified.unlink()
        modified.symlink_to(wheel)
        check("symlink_wheel", contract(HOOKS), 2, artifact=modified)
    return {"status":"passed", "cases":results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    print(json.dumps(probe(parser.parse_args().wheel.resolve(strict=True)), indent=2))
