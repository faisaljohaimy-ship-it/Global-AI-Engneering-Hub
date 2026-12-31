"""Construct fixed bounded integer constraints for one JSON allocation fixture."""

import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


VERSION = "5.5.0.0"
INPUT_LIMIT = 4096
LIBRARY_FILE = "z3/lib/libz3.so.5.5"
PYTHON_FILES = (
    "__init__.py", "z3.py", "z3consts.py", "z3core.py", "z3num.py", "z3poly.py",
    "z3printer.py", "z3rcf.py", "z3regex.py", "z3types.py", "z3util.py",
)


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate object member")
        result[key] = value
    return result


def reject_noninteger(_):
    raise ValueError("allocation inputs only support integers")


def bounded_integer_list(values, limit):
    return (isinstance(values, list) and 1 <= len(values) <= limit
            and all(type(value) is int and 1 <= value <= 64 for value in values))


def read_spec(raw):
    if not 1 <= len(raw) <= INPUT_LIMIT:
        raise ValueError("invalid byte length")
    spec = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=reject_noninteger, parse_float=reject_noninteger)
    if (not isinstance(spec, dict) or set(spec) != {"demands", "capacities", "expected"}
            or spec["expected"] not in ("sat", "unsat") or not bounded_integer_list(spec["demands"], 8)
            or not bounded_integer_list(spec["capacities"], 4)):
        raise ValueError("unexpected allocation schema or bounds")
    return spec


def stage_solver(root):
    (root / "z3" / "lib").mkdir(parents=True)
    files = [f"z3/{name}" for name in PYTHON_FILES] + [LIBRARY_FILE]
    with ZipFile("/tool/z3.whl") as wheel:
        for name in files:
            with wheel.open(name) as member, (root / name).open("xb") as destination:
                shutil.copyfileobj(member, destination)


def solve(z3, demands, capacities):
    solver = z3.SolverFor("QF_LIA")
    solver.set(timeout=1500)
    bins = [z3.Int(f"bin_{i}") for i in range(len(demands))]
    for bin_index in bins:
        solver.add(bin_index >= 0, bin_index < len(capacities))
    for index, capacity in enumerate(capacities):
        usage = z3.Sum([z3.If(bin_index == index, demand, 0) for bin_index, demand in zip(bins, demands)])
        solver.add(usage <= capacity)
    result = solver.check()
    if result == z3.unsat:
        return "unsat", False
    if result != z3.sat:
        raise RuntimeError("inconclusive solver result")
    model = solver.model()
    usage = [0] * len(capacities)
    for bin_index, demand in zip(bins, demands):
        index = model.eval(bin_index).as_long()
        if not 0 <= index < len(capacities):
            raise RuntimeError("solver gave an out-of-range bin index")
        usage[index] += demand
    if any(used > capacity for used, capacity in zip(usage, capacities)):
        raise RuntimeError("solver witness exceeded a capacity")
    return "sat", True


def main():
    parent_network = os.environ["F1_Z3_PARENT_NETNS"]
    if os.readlink("/proc/self/ns/net") == parent_network:
        return 3
    try:
        spec = read_spec(sys.stdin.buffer.read(INPUT_LIMIT + 1))
    except (ValueError, RecursionError):
        return 2
    with TemporaryDirectory(dir="/stage") as directory:
        stage_solver(Path(directory))
        sys.path.insert(0, directory)
        import z3

        if z3.get_full_version() != VERSION:
            return 3
        try:
            actual, validated = solve(z3, spec["demands"], spec["capacities"])
        except RuntimeError:
            return 3
    print(json.dumps({"version": VERSION, "expected": spec["expected"], "actual": actual,
                      "items": len(spec["demands"]), "bins": len(spec["capacities"]),
                      "witness_validated": validated}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
