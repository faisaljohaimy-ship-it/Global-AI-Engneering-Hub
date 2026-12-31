"""Command line for FIQR. Every command is offline and only reads its inputs, except `bench --out`.

Exit codes: 0 done; 1 the solver ran and found no feasible plan or answer, or no
solver was admitted; 2 the input was refused, including a problem a solver declines
for its size; 3 the chosen solver is not installed on this host.

`solve`, `plan`, `bench` and `select` share one table of named configurations
(`bench.ASSIGNMENT_CONFIGURATIONS`, `bench.SCHEDULE_CONFIGURATIONS`). A record this
checkout made measured each name with the parameters `solve` and `plan` run; `select`
prints the recorded parameters and `sourcesMatch`, whether the source digests the record
states are this checkout's. That does not authenticate the record: an edited record can
state anything, so a record is trusted by its SHA-256, not by its contents.
"""

import argparse
import hashlib
import json
import os
import stat
import sys

from engineering_os import orchestration
from engineering_os.fiqr import bench, contract, portfolio, schedule
from engineering_os.fiqr.problem import AssignmentProblem, ProblemError

MAX_INPUT = 4 * 1024 * 1024
MAX_SLOTS = 1024


def _load(path):
    """Read a regular file of at most MAX_INPUT bytes. A device, pipe or folder is refused unread;
    a larger file is refused after reading exactly MAX_INPUT + 1 bytes.

    The file is opened without blocking, so a named pipe with no writer is refused
    at once instead of holding the command forever. It is read with `os.read` on the
    descriptor, so no buffer reads past MAX_INPUT + 1 bytes, and the descriptor is
    closed exactly once.
    """
    chunks, size = [], 0
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError(f"{path} is not a regular file")
        while size <= MAX_INPUT:
            chunk = os.read(descriptor, MAX_INPUT + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    finally:
        os.close(descriptor)
    if size > MAX_INPUT:
        raise ValueError(f"{path} is larger than {MAX_INPUT} bytes")
    data = b"".join(chunks)
    return orchestration.load_json(data.decode("utf-8")), data


def _exit(result, answer):
    """0 for an answer; 3 when the solver is not installed; 2 when it declined the problem; else 1."""
    if result[answer] is not None:
        return 0
    if result.get("status") == "unavailable":
        return 3
    return 2 if result.get("status") == "refused" else 1


def _print(value):
    print(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False))


def _capacity(values):
    capacity = {}
    for value in values:
        engine, _, slots = value.partition("=")
        if not engine or not slots.isdigit() or engine in capacity or not 1 <= int(slots) <= MAX_SLOTS:
            raise ValueError(f"--capacity takes ENGINE=SLOTS (1 to {MAX_SLOTS}) once per engine")
        capacity[engine] = int(slots)
    return capacity


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m engineering_os.fiqr", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("validate-task", help="validate F1QuantumTask records (a JSON object or list)")
    check.add_argument("path")
    check.add_argument("--allowed-root", action="append")
    plan = commands.add_parser("plan", help="schedule a JSON list of tasks; prints a proposal, runs nothing")
    plan.add_argument("path")
    plan.add_argument("--capacity", action="append", required=True, metavar="ENGINE=SLOTS")
    plan.add_argument("--solver", choices=sorted(bench.SCHEDULE_CONFIGURATIONS), default="critical-path-sgs")
    plan.add_argument("--budget", type=float)
    solve = commands.add_parser("solve", help="solve an assignment problem JSON")
    solve.add_argument("path")
    solve.add_argument("--solver", choices=sorted(bench.ASSIGNMENT_CONFIGURATIONS), default="greedy+local-search")
    solve.add_argument("--seed", type=int, default=0)
    run = commands.add_parser("bench", help="run the benchmark lab")
    run.add_argument("--quick", action="store_true")
    run.add_argument("--seed", type=int, default=20261205)
    run.add_argument("--out")
    select = commands.add_parser("select", help="select a solver from a benchmark record")
    select.add_argument("--evidence", required=True)
    select.add_argument("--suite", required=True)
    select.add_argument("--max-ms", type=float, required=True)
    select.add_argument("--max-cost-usd", type=float, default=0.0)
    select.add_argument("--min-feasibility", type=float, default=0.9)
    select.add_argument("--min-trials", type=int, default=10)
    report = commands.add_parser("report", help="print the Markdown result tables of a benchmark record")
    report.add_argument("--evidence", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate-task":
            value, _ = _load(args.path)
            if isinstance(value, list):
                tasks = [contract.validate_task(item, args.allowed_root) for item in value]
                _print({"tasks": tasks, "graph": contract.validate_graph(value)})
            else:
                _print(contract.validate_task(value, args.allowed_root))
        elif args.command == "plan":
            value, _ = _load(args.path)
            if not isinstance(value, list):
                raise ValueError("plan takes a JSON list of tasks")
            problem = schedule.from_tasks(value, _capacity(args.capacity), budget=args.budget)
            function, kwargs = bench.SCHEDULE_CONFIGURATIONS[args.solver]
            result = function(problem, **kwargs)
            result["configuration"] = args.solver
            result["note"] = "a proposal only: no agent was started and no repository was changed"
            _print(result)
            return _exit(result, "plan")
        elif args.command == "solve":
            value, _ = _load(args.path)
            function, kwargs = bench.ASSIGNMENT_CONFIGURATIONS[args.solver]
            result = function(AssignmentProblem.from_json(value), seed=args.seed, **kwargs)
            result["configuration"] = args.solver
            _print(result)
            return _exit(result, "assignment")
        elif args.command == "bench":
            record = bench.run(quick=args.quick, seed=args.seed)
            if args.out:
                digest = bench.write(record, args.out)
                print(f"{args.out} sha256 {digest}")
            else:
                _print(record)
        elif args.command == "select":
            record, raw = _load(args.evidence)
            digest = hashlib.sha256(raw).hexdigest()
            # Verification of 8daa53f: `select` and `report` refuse the same malformed records.
            bench.check_record(record)
            candidates = portfolio.candidates_from_evidence(record, digest, args.suite)
            result = portfolio.select_solver(candidates, max_ms=args.max_ms, max_cost_usd=args.max_cost_usd,
                                             min_feasibility=args.min_feasibility, min_trials=args.min_trials)
            result["evidence"] = {"sha256": digest, "suite": args.suite}
            # The recorded parameters of each ranked name, and whether the record states this
            # checkout's source digests. Neither authenticates the record (see the module docstring).
            result["configurations"], result["sourcesMatch"] = portfolio.recorded_configurations(
                record, args.suite, [row["name"] for row in result["ranking"]])
            _print(result)
            return 0 if result["selected"] is not None else 1
        elif args.command == "report":
            record, _ = _load(args.evidence)
            print(bench.markdown(record), end="")
    except (contract.ContractError, ProblemError, schedule.ScheduleError, portfolio.PortfolioError,
            orchestration.CoordinationError, ValueError, OSError, RecursionError) as exc:
        print(f"fiqr: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
