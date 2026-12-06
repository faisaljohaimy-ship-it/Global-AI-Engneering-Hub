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
- a run the solver refused (a problem past its size limit) is counted in `refusedRuns`,
  and is neither a trial nor a timing;
- every name is one configuration (`ASSIGNMENT_CONFIGURATIONS`, `SCHEDULE_CONFIGURATIONS`):
  `solve`, `plan` and `select` use the same table, so a selected name runs as measured;
- memory is the tracemalloc peak of one extra run on the first instance of a suite: Python
  allocations only, so native memory (OR-Tools' C++ solver) is not counted.
"""

import hashlib
import json
import math
import pathlib
import platform
import random
import re
import statistics
import sys
import time
import tracemalloc
import unicodedata

from engineering_os.fiqr import problem as assignment
from engineering_os.fiqr import qaoa, schedule, solvers

SCHEMA = "fiqr.bench/1.2.0"
# The most runs a record may count for one solver: `portfolio` reads trials as integers up to this.
MAX_RUNS = 10 ** 12
# Verification of 5e86870 (EV10-03): `bench --seed 10**309` ran and wrote a record whose seeds
# are past the float range, which `report` and `select` refuse. Verification of 79a47a0 (E-R11-03):
# the bound is a choice, a signed 64-bit integer, well inside the float range the check needs;
# -2**63 was refused although it is one.
MIN_SEED, MAX_SEED = -2 ** 63, 2 ** 63 - 1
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
    # Verification of 79a47a0 (E-R11-01): a gap within the tolerance below 0 is rounding, and the
    # record check holds every gap figure at 0 or more.
    return max(gap, 0.0)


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
    # Review of a50df05: refused runs are counted, and kept out of trials, timings and means; a
    # solver refused on some instances showed as fully feasible, with near-zero refusals as times.
    measured = [row for row in rows if row["status"] not in ("unavailable", "refused")]
    gaps = [row["gap"] for row in measured if row.get("gap") is not None]
    wall = [row["wallMs"] for row in measured]
    cpu = [row["cpuMs"] for row in measured]
    # Re-review of the fixes: a solver both refused and not installed (CP-SAT checks its bound
    # before it imports OR-Tools) is recorded as unavailable, not as refused everywhere.
    status = "measured" if measured or not rows else \
        "unavailable" if any(row["status"] == "unavailable" for row in rows) else "refused"
    params = [row["params"] for row in rows]
    keys = sorted({key for value in params for key in value})
    fixed = {key: params[0].get(key) for key in keys if all(value.get(key) == params[0].get(key) for value in params)}
    derived = {key: [value.get(key) for value in params] for key in keys if key not in fixed}
    trials = [row for row in measured if not row["provenInfeasible"]]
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
        "provenInfeasibleRuns": sum(1 for row in measured if row["provenInfeasible"]),
        "refusedRuns": sum(1 for row in rows if row["status"] == "refused"),
        "failedRunsBreaking": dict(sorted(failed.items())),
        "optimalHits": sum(1 for row in trials if row.get("gap") is not None and row["gap"] <= 1e-9),
        "gap": None if not gaps else _gap_summary(gaps, seed),
        "wallMs": None if status != "measured" else {"p50": _percentile(wall, 0.5), "p95": _percentile(wall, 0.95)},
        "cpuMsMean": None if status != "measured" else statistics.fmean(cpu),
        "peakKiBFirstInstance": next((row["peakKiB"] for row in rows if row.get("peakKiB") is not None), None),
    }
    # Re-review of the fixes: a solver refused on every instance keeps the sizes it was refused
    # for (such as the QUBO size QAOA declines), from its refused runs.
    extras = [row["extra"] for row in (measured or rows) if row.get("extra")]
    if extras:
        keys = sorted({key for extra in extras for key, value in extra.items() if isinstance(value, (int, float))})
        summary["means"], summary["ranges"] = {}, {}
        for key in keys:
            values = [extra[key] for extra in extras if key in extra]
            summary["ranges"][key] = [min(values), max(values)]
            summary["means"][key] = _within(statistics.fmean(values), min(values), max(values))
    return summary


def _within(value, low, high):
    """`value` held to [low, high] as a float: a mean or a bootstrap bound may round one step past the
    values it summarises, and the record check holds each to them (verification of 79a47a0, E-R11-01)."""
    return float(min(max(value, low), high))


def _gap_summary(gaps, seed):
    low, high = min(gaps), max(gaps)
    return {"mean": _within(statistics.fmean(gaps), low, high), "max": high,
            "ci95": [_within(value, low, high) for value in _bootstrap(gaps, seed)], "n": len(gaps)}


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
                qubits = details["circuit"]["qubits"]
                extra = {"groundStateProbability": details["groundStateProbability"],
                         "groundStateFeasible": details["groundStateFeasible"],
                         "feasibleShotFraction": details["feasibleShotFraction"],
                         "distinctBitstrings": details["distinctBitstrings"],
                         "bitstringCoverage": details["distinctBitstrings"] / 2 ** qubits,
                         "qubits": qubits, "cx": details["circuit"]["cx"],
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


def _schedule_suite(name, sizes, seeds, base_seed, cpsat_limit=None):
    """`cpsat_limit` shortens CP-SAT's time limit for tests; a recorded run uses the configuration."""
    instances = [schedule.random_schedule(seed, **sizes) for seed in seeds]
    table = dict(SCHEDULE_CONFIGURATIONS)
    if cpsat_limit is not None:
        table["cp-sat"] = (schedule.solve_cpsat, dict(table["cp-sat"][1], time_limit=cpsat_limit))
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

# Review of a50df05: one table of named configurations for the bench, `solve`, `plan` and `select`.
# `select` ranked names measured with these parameters while `solve` ran the library defaults.
ASSIGNMENT_CONFIGURATIONS = {
    "exhaustive": (solvers.solve_exhaustive, {}),
    "greedy": (solvers.solve_greedy, {}),
    "greedy+local-search": (solvers.solve_local_search, {}),
    "simulated-annealing": (solvers.solve_annealing, {"sweeps": 200, "restarts": 6}),
    "parallel-tempering": (solvers.solve_tempering, {"sweeps": 200, "replicas": 6}),
    "simulated-quantum-annealing": (solvers.solve_sqa, {"sweeps": 150, "slices": 12}),
    "qaoa-simulated-p1": (qaoa.solve_qaoa, {"depth": 1, "shots": 1024, "restarts": 2, "max_evals": 120}),
    "qaoa-simulated-p2": (qaoa.solve_qaoa, {"depth": 2, "shots": 1024, "restarts": 2, "max_evals": 160}),
    "qaoa-simulated-p1-cvar": (qaoa.solve_qaoa, {"depth": 1, "shots": 1024, "restarts": 2, "max_evals": 120,
                                                 "cvar": 0.2}),
}
SCHEDULE_CONFIGURATIONS = {
    "critical-path-sgs": (schedule.solve_greedy, {}),
    "sgs-annealing": (schedule.solve_annealing, {"iterations": 1500}),
    "cp-sat": (schedule.solve_cpsat, {"time_limit": 10.0, "workers": 1}),
}
SMALL_ONLY = ("qaoa-simulated-p2", "qaoa-simulated-p1-cvar")  # the medium suite's QUBOs exceed the qubit limit


def assignment_table(suite):
    """The named configurations one assignment suite measures."""
    return {name: configuration for name, configuration in ASSIGNMENT_CONFIGURATIONS.items()
            if suite == "assignment-small" or name not in SMALL_ONLY}


def run(quick=False, seed=20261205):
    """Run every suite and return the evidence record (nothing is written here)."""
    if type(seed) is not int or not MIN_SEED <= seed <= MAX_SEED:
        raise ValueError(f"the seed must be an integer from {MIN_SEED} to {MAX_SEED}")
    reps = 3 if quick else 10
    suites = [
        _assignment_suite("assignment-small", ASSIGNMENT_SUITES["assignment-small"], range(seed, seed + reps),
                          assignment_table("assignment-small"), seed),
        _assignment_suite("assignment-medium", ASSIGNMENT_SUITES["assignment-medium"],
                          range(seed + 100, seed + 100 + reps), assignment_table("assignment-medium"), seed),
        _schedule_suite("schedule-12", {"jobs": 12, "engines": 2, "slots": 2}, range(seed + 200, seed + 200 + reps),
                        seed),
        _schedule_suite("schedule-30", {"jobs": 30, "engines": 3, "slots": 2, "budget_ratio": 1.3},
                        range(seed + 300, seed + 300 + reps), seed),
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
    return ", ".join(f"{_md(kind)} {count}" for kind, count in kinds.items()) or "–"


# Verification of ed80f0c (EV12-04): a '|' in a rule kind split its cell, so the row had more cells
# than its header. Verification of 63d89e4 (EV13-01): escaping only '|' left a backslash before it,
# which then escaped the backslash and split the cell, and raw HTML, which added cells or rows. Every
# string `report` prints from a record passes through `_md`, which escapes each character that can
# change a table's cells or rows or start an HTML tag, an entity, a link, a code span or emphasis.
# Verification of d1cad33 (EV14-01, EV14-02): GitHub's Markdown also links a URL, a 'www.' name and an
# e-mail address that no character above starts, and some renderers read '$' as math. CommonMark lets
# a backslash escape any ASCII punctuation character, and an escaped one is plain text, so `_md` now
# escapes them all but '-', which starts markup (a list item, a rule or a heading's underline) only at
# the start of a line, where `report` prints no string: a string can start no construct with them.
MARKDOWN = re.compile(r"([!-,./:-@\[-`{-~])")


def _md(value):
    return MARKDOWN.sub(r"\\\1", str(value))


def _code(text):
    """`text` as a code span: inside one nothing is escaped, so the fence is longer than any run of
    backticks in it, with a space at each end where CommonMark would otherwise change the text.

    Verification of d1cad33 (EV14-04): CommonMark strips one space from each end of a span that starts
    and ends with one and is not all spaces, and an empty span is no span. A space at each end is now
    added for those too, as for a text that starts or ends with a backtick, and CommonMark strips it.
    """
    text = str(text)
    fence = "`" * (max((len(run) for run in re.findall("`+", text)), default=0) + 1)
    spaced = text.startswith(" ") and text.endswith(" ") and text.strip(" ")
    pad = " " if not text or text.startswith("`") or text.endswith("`") or spaced else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _feasible(stats):
    refused = stats["refusedRuns"]
    return f"{stats['feasible']}/{stats['runs']}" + (f" ({refused} refused)" if refused else "")


def _span(stats, key, digits=0):
    low, high = stats["ranges"][key]
    return f"{low:.{digits}f}" if low == high else f"{low:.{digits}f}–{high:.{digits}f}"


def markdown(record):
    """The README's result tables, generated from a record so the two cannot drift apart.

    A record `check_record` refuses raises ValueError.
    """
    return _markdown(check_record(record))


def check_record(record):
    """Raise ValueError unless `record` is a well-formed record of this schema; return it.

    `report` and `select` refuse the same records. Verification of 5ab95bb: `suites` as an object
    or a string printed a header-only report, and a float literal such as 1e400, which JSON reads
    as inf, printed "inf". Verification of 8daa53f: `report` printed runs of 10**12 + 1, true, -1,
    "ten" or null and an empty suite list, and `select` ranked from a record holding a number that
    is not finite in a field it does not read.

    A record passes only if `report` can print it and `select` can read every one of its suites.
    Among others, it is refused when its suites are not a non-empty list of objects, a number
    anywhere is not finite or is an integer past the float range, or a solver's status, counts,
    times, memory, gap or cost, or the means and ranges of its per-instance figures, do not have
    the types and bounds `bench.run` writes.
    """
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise ValueError(f"not a {SCHEMA} record")
    suites = record.get("suites")
    if not isinstance(suites, list) or not suites or not all(isinstance(suite, dict) for suite in suites):
        raise ValueError(f"a malformed {SCHEMA} record: suites must be a non-empty list of objects")
    _all_finite(record)
    names = set()
    for suite in suites:
        name = suite.get("suite")
        if not isinstance(name, str) or not isinstance(suite.get("size"), dict) \
                or not isinstance(suite.get("solvers"), dict):
            raise ValueError(f"a malformed {SCHEMA} record: a suite needs a name, a size and solvers")
        # Verification of 63d89e4 (EV13-01, EV13-04): a suite's name is printed as a title, so raw HTML
        # in one rendered as a table, and an invisible character made two names look alike. It is now
        # a short lowercase identifier, as a solver's name is. Verification of d1cad33 (EV14-08): the
        # message now says what one is.
        if not NAME.fullmatch(name):
            raise _malformed(f"suite {name!r}", f"a suite's name must be {IDENTIFIER}")
        if name in names:
            raise _malformed(f"suite {name!r}", "two suites have this name")
        names.add(name)
        # Verification of 79a47a0 (E-R11-05): a missing count was read as 0, so a missing
        # `instances` was reported as an excess. `bench` writes all three.
        counts = [_count(suite.get(key), f"suite {name!r}: {key}")
                  for key in ("instances", "optimumKnown", "infeasibleInstances")]
        # Verification of 5e86870 (EV10-05): `bench` counts each instance as proven optimal,
        # proven infeasible or neither, so the two counts never exceed the instances.
        if counts[1] + counts[2] > counts[0]:
            raise _malformed(f"suite {name!r}", "optimumKnown and infeasibleInstances exceed instances")
        for solver, stats in suite["solvers"].items():
            _check_statistics(stats, f"suite {name!r}, solver {solver!r}", *counts)
    _check_versions(record)
    from engineering_os.fiqr import portfolio  # portfolio imports this module, so not at the top
    try:
        # Verification of 4b29f85: each suite is read once (a lookup by name scanned every suite).
        for suite in suites:
            portfolio.candidates_from_suite(suite, "0" * 64)
        _markdown(record)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError, ValueError) as exc:
        # Review of a50df05: `report` on a malformed record printed a traceback and exited 1.
        # Re-review of the fixes: a JSON integer past the float range raised OverflowError.
        raise ValueError(f"a malformed {SCHEMA} record: {exc}") from None
    return record


NAME = re.compile(r"[a-z0-9][a-z0-9+._-]{0,63}")
IDENTIFIER = ("a short lowercase identifier: 1 to 64 characters of a-z, 0-9, '+', '.', '_' and '-', "
              "the first a letter or digit")


def _check_versions(record):
    """The optional packages' versions and the Qiskit cross-check, as `bench` writes them.

    Verification of d1cad33 (EV14-07): neither was checked, so `report` printed "agrees: yes" for a
    cross-check whose largest difference was 0.5, and qubits of -6. `bench` writes a version as a
    string (or "unknown"), or null when the package is absent, and the cross-check as null or an
    object whose agreement is its largest difference below 1e-9.
    """
    optional = record.get("optional")
    if not isinstance(optional, dict):
        raise _malformed("optional", "must be an object")
    for name in ("ortools", "qiskit"):
        version = optional.get(name)
        if version is not None and (not isinstance(version, str) or not version):
            raise _malformed(f"optional.{name}", "must be a non-empty version string or null")
    check = record.get("crossCheck")
    if check is None:
        return
    if not isinstance(check, dict) or not isinstance(check.get("qiskit"), str) or not check["qiskit"]:
        raise _malformed("crossCheck", "must be null or an object with Qiskit's version")
    for key in ("qubits", "depthP"):
        if type(check.get(key)) is not int or not 1 <= check[key] <= MAX_RUNS:
            raise _malformed(f"crossCheck.{key}", f"must be an integer from 1 to {MAX_RUNS}")
    difference = _real(check.get("maxProbabilityDifference"), "crossCheck.maxProbabilityDifference")
    if difference < 0:
        raise _malformed("crossCheck.maxProbabilityDifference", "is negative")
    if type(check.get("agrees")) is not bool or check["agrees"] != (difference < 1e-9):
        raise _malformed("crossCheck.agrees", "must be true exactly when the largest difference is below 1e-9")


def _malformed(where, what):
    return ValueError(f"a malformed {SCHEMA} record: {where}: {what}")


def _count(value, where):
    if type(value) is not int or not 0 <= value <= MAX_RUNS:
        raise _malformed(where, f"must be an integer from 0 to {MAX_RUNS}")
    return value


def _real(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _malformed(where, "must be a number")
    return value


def _check_statistics(stats, where, instances, optimum_known, infeasible):
    if not isinstance(stats, dict) or stats.get("status") not in ("measured", "refused", "unavailable") \
            or not isinstance(stats.get("family"), str):
        raise _malformed(where, "needs a status (measured, refused or unavailable) and a family")
    runs = _count(stats.get("runs"), f"{where}: runs")
    for key in ("feasible", "optimalHits"):
        if _count(stats.get(key), f"{where}: {key}") > runs:
            raise _malformed(where, f"{key} exceeds runs")
    _count(stats.get("refusedRuns"), f"{where}: refusedRuns")
    if _real(stats.get("costUsd"), f"{where}: costUsd") < 0:
        raise _malformed(where, "costUsd is negative")
    wall = stats.get("wallMs")
    if wall is not None:
        if not isinstance(wall, dict) or any(_real(wall.get(key), f"{where}: wallMs.{key}") < 0 for key in ("p50", "p95")):
            raise _malformed(where, "wallMs needs p50 and p95 of at least 0")
        if wall["p50"] > wall["p95"]:
            raise _malformed(where, "wallMs.p50 exceeds wallMs.p95")
    gap = stats.get("gap")
    if gap is not None:
        if not isinstance(gap, dict):
            raise _malformed(where, "gap must be an object or null")
        _real(gap.get("mean"), f"{where}: gap.mean")
        interval = gap.get("ci95")
        if not isinstance(interval, list) or len(interval) != 2:
            raise _malformed(where, "gap.ci95 must be a pair of numbers")
        for value in interval:
            _real(value, f"{where}: gap.ci95")
        if interval[0] > interval[1]:
            raise _malformed(where, "gap.ci95 must run from low to high")
        # Verification of 4b29f85 (F4): the README promised the types and ranges `bench` writes for
        # every statistic, but gap.max, gap.n, cpuMsMean, peakKiBFirstInstance and
        # provenInfeasibleRuns were unchecked. A gap is recorded only for a feasible run against a
        # proven optimum, so n runs from 1 to the feasible runs, and every optimal run has a gap.
        _real(gap.get("max"), f"{where}: gap.max")
        if not 1 <= _count(gap.get("n"), f"{where}: gap.n") <= stats["feasible"] or stats["optimalHits"] > gap["n"]:
            raise _malformed(where, "gap.n must run from the optimal runs (and 1) to the feasible runs")
        # Verification of 79a47a0 (E-R11-01, E-R11-02): `bench` writes every gap figure from 0 to the
        # largest gap, and a gap only against a proven optimum.
        if gap["n"] > optimum_known:
            raise _malformed(where, "gap.n exceeds the suite's optimumKnown")
        if not 0 <= gap["mean"] <= gap["max"]:
            raise _malformed(where, "gap.mean must run from 0 to gap.max")
        if interval[0] < 0 or interval[1] > gap["max"]:
            raise _malformed(where, "gap.ci95 must lie within 0 to gap.max")
    elif stats["optimalHits"]:
        raise _malformed(where, "optimal runs need a gap")
    proven = _count(stats.get("provenInfeasibleRuns"), f"{where}: provenInfeasibleRuns")
    cpu = stats.get("cpuMsMean")
    if cpu is not None and _real(cpu, f"{where}: cpuMsMean") < 0:
        raise _malformed(where, "cpuMsMean is negative")
    peak = stats.get("peakKiBFirstInstance")
    if peak is not None and _real(peak, f"{where}: peakKiBFirstInstance") < 0:
        raise _malformed(where, "peakKiBFirstInstance is negative")
    if stats["status"] == "measured" and (wall is None or cpu is None):
        raise _malformed(where, "a measured solver needs wallMs and cpuMsMean")
    # Verification of 4b29f85: a solver marked refused but holding runs was printed as refused by
    # `report` and selected by `select`. `bench.run` records no run, time or gap for a solver it
    # did not measure, and a refused solver was refused at least once.
    # A gap there is refused above: with no runs there is no feasible run, and gap.n is at least 1.
    if stats["status"] != "measured" and (runs or proven or wall is not None or cpu is not None):
        raise _malformed(where, f"status {stats['status']!r}, but a solver not measured has no runs, "
                                "proven-infeasible runs, wallMs, cpuMsMean or gap")
    if stats["status"] == "refused" and not stats["refusedRuns"]:
        raise _malformed(where, "a refused solver needs refusedRuns")
    # Verification of 79a47a0 (E-R11-02): the counts were compared only with each other, so runs of
    # 1000 in a suite of 10 instances passed and `select` admitted the solver on them. `bench` records
    # one run per instance, as a trial, a proven-infeasible run, a refusal or not available; a solver
    # is refused only when every instance was refused, and measured only when one was run.
    refused = stats["refusedRuns"]
    if runs + proven + refused > instances:
        raise _malformed(where, "runs, provenInfeasibleRuns and refusedRuns exceed the suite's instances")
    if proven > infeasible:
        raise _malformed(where, "provenInfeasibleRuns exceeds the suite's infeasibleInstances")
    if stats["status"] == "measured" and not runs + proven:
        raise _malformed(where, "a measured solver needs a run")
    if stats["status"] == "refused" and refused != instances:
        raise _malformed(where, "a refused solver must have been refused on every instance")
    if stats["status"] == "unavailable" and refused == instances:
        raise _malformed(where, "an unavailable solver cannot have been refused on every instance")
    # `bench` counts each failed trial once per rule it breaks (or as 'no plan'), so every count is at
    # least 1, none exceeds the failed runs, and together they reach them.
    broke = stats.get("failedRunsBreaking")
    if not isinstance(broke, dict) or not all(isinstance(kind, str) for kind in broke):
        raise _malformed(where, "failedRunsBreaking must map rule kinds to counts")
    for kind, count in broke.items():
        if not 1 <= _count(count, f"{where}: failedRunsBreaking.{kind}"):
            raise _malformed(where, f"failedRunsBreaking.{kind} must be at least 1")
        if count > runs - stats["feasible"]:
            raise _malformed(where, f"failedRunsBreaking.{kind} exceeds the failed runs")
    if sum(broke.values()) < runs - stats["feasible"]:
        raise _malformed(where, "failedRunsBreaking counts fewer than the failed runs")
    _check_quantum_fields(stats, where)


# The per-instance figures `bench` keeps as means and ranges: QAOA's, the QUBO size the annealers
# solve, and CP-SAT's ratio of its plan to its lower bound. Shares run from 0 to 1, the counts are
# integers in a range (their means are not), and every figure is at least 0. `groundStateFeasible`
# is true or false on each instance, so its range is a pair of booleans and its mean a share.
SHARES = frozenset({"groundStateProbability", "groundStateFeasible", "feasibleShotFraction", "bitstringCoverage"})
COUNTS = frozenset({"qubits", "distinctBitstrings", "quboVariables", "cx", "logicalDepthEstimate", "evaluations"})
# Verification of ed80f0c (EV12-02): the README counts QAOA's figures among those `report` needs, yet a
# QAOA solver without them passed, and `report` left it out of its QAOA table. `bench` writes all of
# them for each QAOA run it measures, and none for any other run.
QAOA = frozenset({"groundStateProbability", "groundStateFeasible", "feasibleShotFraction", "distinctBitstrings",
                  "bitstringCoverage", "qubits", "cx", "logicalDepthEstimate", "evaluations"})


def _check_quantum_fields(stats, where):
    """The means and ranges of per-instance figures: shares from 0 to 1, counts, at least 0, low <= high.

    Verification of 4b29f85: `report` printed a share of 1e307 as "inf%" and qubits of -5 to -1.
    Verification of 5e86870 (EV10-04): only the figures `report` prints were checked, so a range
    of gate counts of -9 to -1, or of shares of 7 to 9, passed while the README promised the types
    and ranges `bench` writes.
    """
    means, ranges = stats.get("means", {}), stats.get("ranges", {})
    if not isinstance(means, dict) or not isinstance(ranges, dict):
        raise _malformed(where, "means and ranges must be objects")
    for key, value in means.items():
        if key in SHARES and not 0 <= _real(value, f"{where}: means.{key}") <= 1:
            raise _malformed(where, f"means.{key} must be from 0 to 1")
        if _real(value, f"{where}: means.{key}") < 0:
            raise _malformed(where, f"means.{key} is negative")
    for key, span in ranges.items():
        if not isinstance(span, list) or len(span) != 2:
            raise _malformed(where, f"ranges.{key} must be a pair")
        if key == "groundStateFeasible":
            if not all(isinstance(value, bool) for value in span):
                raise _malformed(where, f"ranges.{key} must be a pair of booleans")
            low, high = span
        else:
            check = _count if key in COUNTS else _real
            low, high = (check(value, f"{where}: ranges.{key}") for value in span)
        if key in SHARES and not 0 <= low <= high <= 1:
            raise _malformed(where, f"ranges.{key} must run from low to high within 0 to 1")
        if not 0 <= low <= high:
            raise _malformed(where, f"ranges.{key} must run from low to high, from at least 0")
    # Verification of 79a47a0 (E-R11-02): `bench` writes a mean and a range for each figure, the mean
    # within the range (a share of true values within a pair of booleans).
    if set(means) != set(ranges):
        raise _malformed(where, "means and ranges must name the same figures")
    for key, value in means.items():
        if not ranges[key][0] <= value <= ranges[key][1]:
            raise _malformed(where, f"means.{key} lies outside ranges.{key}")
    # Verification of 63d89e4 (EV13-03): the figures were required of a measured quantum-simulation
    # solver but not refused on any other, so greedy with QAOA's figures was printed as a QAOA solver.
    held = QAOA & means.keys()
    if held and held != QAOA or bool(held) != (stats["status"] == "measured" and stats["family"] == "quantum-simulation"):
        raise _malformed(where, "QAOA's figures must be all present or all absent: present for a measured "
                                "quantum-simulation solver, and absent for every other")


def _all_finite(value, depth=0):
    """Raise ValueError if a number in `value` (nested lists and objects) is not finite, or a
    string or key is not text UTF-8 can encode or holds a control character, a Unicode format
    character (category Cf) or a line or paragraph separator (Zl, Zp).

    An integer past the float range counts as not finite: `report` and `select` read numbers as floats.
    Verification of 4b29f85: JSON allows a lone surrogate ("\\ud800"), which no output can encode, so
    a record passed the check and then `report` or `select`, whichever printed that string, failed.
    Verification of 79a47a0 (E-R11-04): `report` printed control characters raw, so a suite name
    holding an escape sequence or a line break reached the terminal and the Markdown table as is.
    """
    if depth > 64:
        raise ValueError(f"a malformed {SCHEMA} record: nested too deeply")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"a malformed {SCHEMA} record: {value!r} is not a finite number")
    if isinstance(value, int) and not isinstance(value, bool):
        try:
            float(value)
        except OverflowError:
            raise ValueError(f"a malformed {SCHEMA} record: an integer of {value.bit_length()} bits "
                             "is past the float range") from None
    if isinstance(value, str):
        _utf8(value)
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                _utf8(key)
            _all_finite(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _all_finite(item, depth + 1)


CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
FORMAT = frozenset({"Cf", "Zl", "Zp"})


def _utf8(text):
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"a malformed {SCHEMA} record: a string holds {text[exc.start]!r}, "
                         "which is not text (a lone surrogate)") from None
    control = CONTROL.search(text)
    if control:
        raise ValueError(f"a malformed {SCHEMA} record: a string holds {control.group()!r}, "
                         "a control character")
    # Verification of ed80f0c (EV12-04): a format or separator character, such as a right-to-left
    # override or a line separator, also reached the terminal as is. Only text past ASCII can hold one.
    if not text.isascii():
        for character in dict.fromkeys(text):
            if unicodedata.category(character) in FORMAT:
                raise ValueError(f"a malformed {SCHEMA} record: a string holds {character!r}, "
                                 "a Unicode format character or a line or paragraph separator")


def _markdown(record):
    env, optional = record["environment"], record["optional"]
    lines = [f"Recorded with {_code(record['command'])} (seed {_md(record['seed'])}) on {_md(env['implementation'])} "
             f"{_md(env['python'])}, {_md(env['system'])} {_md(env['machine'])}, {_md(env['cpuCount'])} CPUs; OR-Tools "
             f"{_md(optional['ortools'] or 'absent')}, Qiskit {_md(optional['qiskit'] or 'absent')}. Times are this "
             "host's milliseconds. Gap is (objective − proven optimum) / optimum, with a bootstrap 95% interval.", ""]
    check = record.get("crossCheck")
    if check:
        lines += [f"QAOA simulator against Qiskit {_md(check['qiskit'])} `Statevector` ({_md(check['qubits'])} qubits, "
                  f"p={_md(check['depthP'])}): largest probability difference {check['maxProbabilityDifference']:.1e}, "
                  f"agrees: {'yes' if check['agrees'] else 'no'}.", ""]
    for suite in record["suites"]:
        size = ", ".join(f"{_md(key)} {_md(value)}" for key, value in suite["size"].items())
        lines += [f"**{_md(suite['suite'])}** ({size}): {suite['instances']} instances, optimum proven for "
                  f"{suite['optimumKnown']}, proven infeasible {suite.get('infeasibleInstances', 0)}.", "",
                  "| Solver | Family | Feasible | Optimal | Mean gap (95% CI) | p50 ms | p95 ms | Failed runs broke |",
                  "|---|---|---|---|---|---|---|---|"]
        for name, stats in suite["solvers"].items():
            if stats["status"] != "measured":
                lines.append(f"| {_md(name)} | {_md(stats['family'])} | {_md(stats['status'])} | | | | | |")
                continue
            wall = stats["wallMs"]
            lines.append(f"| {_md(name)} | {_md(stats['family'])} | {_feasible(stats)} | {stats['optimalHits']} | "
                         f"{_gap(stats)} | {_number(wall['p50'], 2)} | {_number(wall['p95'], 2)} | {_broke(stats)} |")
        quantum = {name: stats for name, stats in suite["solvers"].items()
                   if stats["status"] == "measured" and "groundStateProbability" in stats.get("means", {})}
        if quantum:
            lines += ["", "| Simulated QAOA | Ground-state probability | Ground state feasible | Feasible shots | "
                          "Qubits | Bit strings sampled (share of all) | CX gates | Logical depth (estimate) |",
                      "|---|---|---|---|---|---|---|---|"]
            for name, stats in quantum.items():
                means = stats["means"]
                low, high = stats["ranges"]["bitstringCoverage"]
                lines.append(f"| {_md(name)} | {means['groundStateProbability']:.3f} | {means['groundStateFeasible']:.0%} | "
                             f"{means['feasibleShotFraction']:.3f} | {_span(stats, 'qubits')} | "
                             f"{_span(stats, 'distinctBitstrings')} ({low:.0%}–{high:.0%}) | {means['cx']:.1f} | "
                             f"{means['logicalDepthEstimate']:.1f} |")
        lines.append("")
    return "\n".join(lines)


def write(record, path):
    data = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    pathlib.Path(path).write_text(data, encoding="utf-8")
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


if __name__ == "__main__":  # pragma: no cover
    sys.exit("use: python3 -m engineering_os.fiqr bench")
