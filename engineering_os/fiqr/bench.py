"""The FIQR benchmark lab: seeded instances, every solver, one validator, recorded statistics.

Rules:
- every solver gets the same seeded instances and fixed parameters, recorded per solver;
- every answer is judged by the problem's own validator, never the solver's verdict;
- a gap is measured only against a proven optimum (exhaustive search or CP-SAT OPTIMAL);
- times are wall and CPU milliseconds on this host, which are not comparable across hosts;
- QAOA runs on a noiseless CPU statevector that enumerates every bit string, so no
  speedup or quantum advantage can follow from it;
- no quantum hardware or paid service is used, and a solver that is not installed is
  recorded as unavailable, not omitted;
- a run on an instance proven infeasible is counted apart: it is not a failure of the
  solver, and it is not a trial of its feasible rate;
- memory is the tracemalloc peak of one extra run on the first instance of a suite: Python
  allocations only, so native memory (OR-Tools' C++ solver) is not counted.
"""

import hashlib
import json
import math
import pathlib
import platform
import random
import statistics
import sys
import time
import tracemalloc

from engineering_os.fiqr import problem as assignment
from engineering_os.fiqr import qaoa, schedule, solvers

SCHEMA = "fiqr.bench/1.1.0"
COST = {"costUsd": 0.0, "costBasis": "local CPU only; no metered or paid service is called"}
ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCES = ("engineering_os/fiqr/__init__.py", "engineering_os/fiqr/contract.py", "engineering_os/fiqr/problem.py",
           "engineering_os/fiqr/qubo.py", "engineering_os/fiqr/solvers.py", "engineering_os/fiqr/qaoa.py",
           "engineering_os/fiqr/schedule.py", "engineering_os/fiqr/portfolio.py", "engineering_os/fiqr/bench.py",
           "engineering_os/fiqr/__main__.py")
CLAIMS = {
    "quantumHardware": "none used",
    "paidService": "none used",
    "speedup": "none claimed; QAOA here is a noiseless CPU simulation that enumerates all 2**n bit strings",
    "timings": "host-specific wall and CPU milliseconds; not comparable across hosts",
    "gaps": "measured only against a proven optimum from exhaustive search or CP-SAT OPTIMAL",
}


def relative_gap(objective, optimum):
    """(objective - optimum) / |optimum|. An answer below a proven optimum means the proof or the
    validator is wrong, so it stops the run instead of being recorded as a negative gap."""
    gap = (objective - optimum) / max(abs(optimum), 1e-12)
    if gap < -1e-9:
        raise AssertionError(f"objective {objective} beats the proven optimum {optimum}")
    return gap


def _percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return None
    position = (len(ordered) - 1) * fraction
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _bootstrap(values, seed, resamples=1000, level=0.95):
    if not values:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(resamples))
    tail = (1 - level) / 2
    return [_percentile(means, tail), _percentile(means, 1 - tail)]


def _timed(function, *args, **kwargs):
    wall, cpu = time.perf_counter(), time.process_time()
    result = function(*args, **kwargs)
    return result, (time.perf_counter() - wall) * 1000.0, (time.process_time() - cpu) * 1000.0


def _peak_kib(function, *args, **kwargs):
    tracemalloc.start()
    try:
        function(*args, **kwargs)
        return tracemalloc.get_traced_memory()[1] / 1024.0
    finally:
        tracemalloc.stop()


def _summary(rows, seed):
    gaps = [row["gap"] for row in rows if row.get("gap") is not None]
    wall = [row["wallMs"] for row in rows]
    cpu = [row["cpuMs"] for row in rows]
    status = "unavailable" if rows and all(row["status"] == "unavailable" for row in rows) else \
        "refused" if rows and all(row["status"] == "refused" for row in rows) else "measured"
    params = [row["params"] for row in rows]
    keys = sorted({key for value in params for key in value})
    fixed = {key: params[0].get(key) for key in keys if all(value.get(key) == params[0].get(key) for value in params)}
    derived = {key: [value.get(key) for value in params] for key in keys if key not in fixed}
    trials = [row for row in rows if row["status"] not in ("unavailable", "refused") and not row["provenInfeasible"]]
    failed = {}
    for row in trials:
        if not row["feasible"]:
            for kind in row.get("rejected") or {"no plan": 1}:
                failed[kind] = failed.get(kind, 0) + 1
    summary = {
        "family": rows[0]["family"] if rows else None,
        "status": status,
        "params": fixed,
        "paramsDerivedPerInstance": derived,
        **COST,
        "runs": len(trials),
        "feasible": sum(1 for row in trials if row["feasible"]),
        "provenInfeasibleRuns": sum(1 for row in rows if row["provenInfeasible"]
                                    and row["status"] not in ("unavailable", "refused")),
        "failedRunsBreaking": dict(sorted(failed.items())),
        "optimalHits": sum(1 for row in trials if row.get("gap") is not None and row["gap"] <= 1e-9),
        "gap": None if not gaps else {"mean": statistics.fmean(gaps), "max": max(gaps),
                                      "ci95": _bootstrap(gaps, seed), "n": len(gaps)},
        "wallMs": None if status != "measured" else {"p50": _percentile(wall, 0.5), "p95": _percentile(wall, 0.95)},
        "cpuMsMean": None if status != "measured" else statistics.fmean(cpu),
        "peakKiBFirstInstance": next((row["peakKiB"] for row in rows if row.get("peakKiB") is not None), None),
    }
    extras = [row["extra"] for row in rows if row.get("extra")]
    if extras:
        keys = sorted({key for extra in extras for key, value in extra.items() if isinstance(value, (int, float))})
        summary["means"] = {key: statistics.fmean(extra[key] for extra in extras if key in extra) for key in keys}
    return summary


def _assignment_suite(name, sizes, seeds, solver_table, base_seed):
    instances = [assignment.random_problem(seed, **sizes) for seed in seeds]
    reference = []
    for instance in instances:
        best, value, _ = assignment.exhaustive(instance)
        reference.append(value)
    results = {}
    for solver_name, (function, kwargs) in solver_table.items():
        rows = []
        for index, (instance, optimum) in enumerate(zip(instances, reference)):
            result, wall, cpu = _timed(function, instance, seed=base_seed + index, **kwargs)
            feasible = result["status"] in ("optimal", "feasible")
            verdict = assignment.evaluate(instance, result["assignment"]) if feasible else None
            if feasible and not verdict["feasible"]:
                raise AssertionError(f"{solver_name} returned an assignment the validator refuses")
            gap = None
            if feasible and optimum is not None:
                gap = relative_gap(verdict["objective"], optimum)
            extra = {}
            details = result.get("details", {})
            if "groundStateProbability" in details:
                extra = {"groundStateProbability": details["groundStateProbability"],
                         "groundStateFeasible": details["groundStateFeasible"],
                         "feasibleShotFraction": details["feasibleShotFraction"],
                         "qubits": details["circuit"]["qubits"], "cx": details["circuit"]["cx"],
                         "logicalDepthEstimate": details["circuit"]["logicalDepthEstimate"],
                         "evaluations": details["evaluations"]}
            elif "qubo" in details:
                extra = {"quboVariables": details["qubo"]["variables"]}
            rows.append({"status": result["status"], "family": result["family"], "feasible": feasible, "gap": gap,
                         "wallMs": wall, "cpuMs": cpu, "extra": extra, "params": result["params"],
                         "rejected": result.get("rejected"), "provenInfeasible": optimum is None,
                         "peakKiB": _peak_kib(function, instance, seed=base_seed + index, **kwargs) if index == 0 else None})
        results[solver_name] = _summary(rows, base_seed)
    return {"suite": name, "kind": "assignment", "instances": len(instances), "size": sizes,
            "instanceSeeds": list(seeds), "optimumKnown": sum(1 for value in reference if value is not None),
            "infeasibleInstances": sum(1 for value in reference if value is None), "solvers": results}


def _schedule_suite(name, sizes, seeds, base_seed, cpsat_limit):
    instances = [schedule.random_schedule(seed, **sizes) for seed in seeds]
    table = {
        "critical-path-sgs": (schedule.solve_greedy, {}),
        "sgs-annealing": (schedule.solve_annealing, {"iterations": 1500}),
        "cp-sat": (schedule.solve_cpsat, {"time_limit": cpsat_limit, "workers": 1}),
    }
    proven, infeasible = {}, set()
    raw = {}
    for solver_name, (function, kwargs) in table.items():
        raw[solver_name] = []
        for index, instance in enumerate(instances):
            result, wall, cpu = _timed(function, instance, seed=base_seed + index, **kwargs)
            # `_answer` replaces a plan `check` refuses with None and status 'infeasible-answer':
            # that is a solver defect, so it stops the run instead of counting as 'no plan'.
            if result["status"] == "infeasible-answer" or (
                    result["plan"] is not None and not schedule.check(instance, result["plan"])["feasible"]):
                raise AssertionError(f"{solver_name} returned a plan the validator refuses: {result['violations']}")
            if solver_name == "cp-sat" and result["status"] == "optimal":
                proven[index] = result["objective"]
            if solver_name == "cp-sat" and result["status"] == "infeasible":
                infeasible.add(index)
            peak = _peak_kib(function, instance, seed=base_seed + index, **kwargs) if index == 0 else None
            raw[solver_name].append((result, wall, cpu, peak))
    results = {}
    for solver_name, (function, kwargs) in table.items():
        rows = []
        for index, (result, wall, cpu, peak) in enumerate(raw[solver_name]):
            feasible = result["status"] in ("optimal", "feasible")
            gap = None
            if feasible and index in proven:
                gap = relative_gap(result["objective"], proven[index])
            rows.append({"status": result["status"], "family": result["family"], "feasible": feasible, "gap": gap,
                         "wallMs": wall, "cpuMs": cpu, "params": result["params"],
                         "rejected": None if feasible else {result["status"]: 1},
                         "provenInfeasible": index in infeasible,
                         "extra": {"lowerBoundRatio": result["objective"] / result["details"]["lowerBound"]} if feasible else {},
                         "peakKiB": peak})
        results[solver_name] = _summary(rows, base_seed)
    return {"suite": name, "kind": "schedule", "instances": len(instances), "size": sizes,
            "instanceSeeds": list(seeds), "optimumKnown": len(proven), "infeasibleInstances": len(infeasible),
            "solvers": results}


def qiskit_cross_check(seed=7):
    """Compare this simulator's QAOA state with Qiskit's Statevector on one small instance.

    Returns None when Qiskit is not installed. The circuit is rebuilt from the Ising
    form (RZ, RZZ, RX), so agreement also checks the QUBO-to-Ising conversion.
    """
    try:
        import qiskit
        from qiskit import QuantumCircuit
        from qiskit.quantum_info import Statevector
    except ImportError:
        return None
    from engineering_os.fiqr.qubo import Formulation
    instance = assignment.random_problem(seed, items=3, engines=2, separations=1, quota_slack=1)
    form = Formulation(instance)
    n = form.qubo.n
    energies = [form.qubo.energy([(k >> q) & 1 for q in range(n)]) for k in range(1 << n)]
    scale = form.qubo.scale()
    gammas, betas = [0.37, 0.81], [0.52, 0.23]
    mine = qaoa._Simulator(energies, scale).state(gammas, betas)
    h, J, _ = form.qubo.ising()
    circuit = QuantumCircuit(n)
    circuit.h(range(n))
    for gamma, beta in zip(gammas, betas):
        for i, value in enumerate(h):
            if value:
                circuit.rz(2 * gamma * value / scale, i)
        for (i, j), value in J.items():
            circuit.rzz(2 * gamma * value / scale, i, j)
        circuit.rx(2 * beta, range(n))
    theirs = Statevector(circuit).probabilities()
    difference = max(abs(a - float(b)) for a, b in zip(mine, theirs))
    return {"qiskit": qiskit.__version__, "qubits": n, "depthP": 2, "maxProbabilityDifference": difference,
            "agrees": difference < 1e-9}


def source_digests():
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in SOURCES}


def _optional(name):
    try:
        module = __import__(name)
        return getattr(module, "__version__", "unknown")
    except ImportError:
        return None


ASSIGNMENT_SUITES = {
    "assignment-small": {"items": 3, "engines": 2, "separations": 1, "quota_slack": 1},
    "assignment-medium": {"items": 9, "engines": 3, "separations": 2, "quota_slack": 0, "budget_ratio": 1.4},
}


def assignment_table(suite):
    """The solvers and fixed parameters of one assignment suite."""
    table = {
        "exhaustive": (solvers.solve_exhaustive, {}),
        "greedy": (solvers.solve_greedy, {}),
        "greedy+local-search": (solvers.solve_local_search, {}),
        "simulated-annealing": (solvers.solve_annealing, {"sweeps": 200, "restarts": 6}),
        "parallel-tempering": (solvers.solve_tempering, {"sweeps": 200, "replicas": 6}),
        "simulated-quantum-annealing": (solvers.solve_sqa, {"sweeps": 150, "slices": 12}),
    }
    if suite == "assignment-small":
        table["qaoa-simulated-p1"] = (qaoa.solve_qaoa, {"depth": 1, "shots": 1024, "restarts": 2, "max_evals": 120})
        table["qaoa-simulated-p2"] = (qaoa.solve_qaoa, {"depth": 2, "shots": 1024, "restarts": 2, "max_evals": 160})
        table["qaoa-simulated-p1-cvar"] = (qaoa.solve_qaoa, {"depth": 1, "shots": 1024, "restarts": 2,
                                                             "max_evals": 120, "cvar": 0.2})
    else:
        table["qaoa-simulated-p1"] = (qaoa.solve_qaoa, {"depth": 1, "shots": 1024, "restarts": 1, "max_evals": 60})
    return table


def run(quick=False, seed=20261205):
    """Run every suite and return the evidence record (nothing is written here)."""
    reps = 3 if quick else 10
    suites = [
        _assignment_suite("assignment-small", ASSIGNMENT_SUITES["assignment-small"], range(seed, seed + reps),
                          assignment_table("assignment-small"), seed),
        _assignment_suite("assignment-medium", ASSIGNMENT_SUITES["assignment-medium"],
                          range(seed + 100, seed + 100 + reps), assignment_table("assignment-medium"), seed),
        _schedule_suite("schedule-12", {"jobs": 12, "engines": 2, "slots": 2}, range(seed + 200, seed + 200 + reps),
                        seed, 5.0),
        _schedule_suite("schedule-30", {"jobs": 30, "engines": 3, "slots": 2, "budget_ratio": 1.3},
                        range(seed + 300, seed + 300 + reps), seed, 10.0),
    ]
    return {
        "schema": SCHEMA,
        "command": "python3 -m engineering_os.fiqr bench" + (" --quick" if quick else ""),
        "seed": seed,
        "environment": {"python": platform.python_version(), "implementation": platform.python_implementation(),
                        "machine": platform.machine(), "system": platform.system(), "cpuCount": __import__("os").cpu_count()},
        "optional": {"ortools": _optional("ortools"), "qiskit": _optional("qiskit")},
        "sources": source_digests(),
        "claims": CLAIMS,
        "crossCheck": qiskit_cross_check(),
        "suites": suites,
    }


def _number(value, digits):
    return "–" if value is None else f"{value:.{digits}f}"


def _gap(stats):
    gap = stats.get("gap")
    if not gap:
        return "–"
    low, high = gap["ci95"]
    return f"{gap['mean']:.3f} ({low:.3f} to {high:.3f})"


def _broke(stats):
    kinds = stats.get("failedRunsBreaking") or {}
    return ", ".join(f"{kind} {count}" for kind, count in kinds.items()) or "–"


def markdown(record):
    """The README's result tables, generated from a record so the two cannot drift apart."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise ValueError(f"not a {SCHEMA} record")
    env, optional = record["environment"], record["optional"]
    lines = [f"Recorded with `{record['command']}` (seed {record['seed']}) on {env['implementation']} {env['python']}, "
             f"{env['system']} {env['machine']}, {env['cpuCount']} CPUs; OR-Tools {optional['ortools'] or 'absent'}, "
             f"Qiskit {optional['qiskit'] or 'absent'}. Times are this host's milliseconds. Gap is "
             "(objective − proven optimum) / optimum, with a bootstrap 95% interval.", ""]
    check = record.get("crossCheck")
    if check:
        lines += [f"QAOA simulator against Qiskit {check['qiskit']} `Statevector` ({check['qubits']} qubits, "
                  f"p={check['depthP']}): largest probability difference {check['maxProbabilityDifference']:.1e}, "
                  f"agrees: {'yes' if check['agrees'] else 'no'}.", ""]
    for suite in record["suites"]:
        size = ", ".join(f"{key} {value}" for key, value in suite["size"].items())
        lines += [f"**{suite['suite']}** ({size}): {suite['instances']} instances, optimum proven for "
                  f"{suite['optimumKnown']}, proven infeasible {suite.get('infeasibleInstances', 0)}.", "",
                  "| Solver | Family | Feasible | Optimal | Mean gap (95% CI) | p50 ms | p95 ms | Failed runs broke |",
                  "|---|---|---|---|---|---|---|---|"]
        for name, stats in suite["solvers"].items():
            if stats["status"] != "measured":
                lines.append(f"| {name} | {stats['family']} | {stats['status']} | | | | | |")
                continue
            wall = stats["wallMs"]
            lines.append(f"| {name} | {stats['family']} | {stats['feasible']}/{stats['runs']} | {stats['optimalHits']} | "
                         f"{_gap(stats)} | {_number(wall['p50'], 2)} | {_number(wall['p95'], 2)} | {_broke(stats)} |")
        quantum = {name: stats for name, stats in suite["solvers"].items()
                   if stats["status"] == "measured" and "groundStateProbability" in stats.get("means", {})}
        if quantum:
            lines += ["", "| Simulated QAOA | Ground-state probability | Ground state feasible | Feasible shots | "
                          "Qubits | CX gates | Logical depth (estimate) |", "|---|---|---|---|---|---|---|"]
            for name, stats in quantum.items():
                means = stats["means"]
                lines.append(f"| {name} | {means['groundStateProbability']:.3f} | {means['groundStateFeasible']:.0%} | "
                             f"{means['feasibleShotFraction']:.3f} | {means['qubits']:.1f} | {means['cx']:.1f} | "
                             f"{means['logicalDepthEstimate']:.1f} |")
        lines.append("")
    return "\n".join(lines)


def write(record, path):
    data = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    pathlib.Path(path).write_text(data, encoding="utf-8")
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


if __name__ == "__main__":  # pragma: no cover
    sys.exit("use: python3 -m engineering_os.fiqr bench")
