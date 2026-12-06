"""Solver portfolio selection from measured benchmark records only.

A candidate's numbers must come from a benchmark evidence file, named by its
SHA-256. Without enough trials, a candidate is not ranked at all, rather than
ranked on a guess. The policy is deterministic: one input always gives one
answer. Adaptive (bandit or Bayesian) selection is not implemented here.
"""

import importlib
import math
import re
from dataclasses import dataclass

from engineering_os.fiqr import bench

POLICY = "fiqr.portfolio/1.1.0"
RECORD_SCHEMA = bench.SCHEMA
DIGEST = re.compile(r"[0-9a-f]{64}")
FAMILIES = ("classical-exact", "classical-heuristic", "quantum-inspired", "quantum-simulation", "quantum-hardware")
# Solvers that need an optional package, and the module that must import for them to run.
NEEDS = {"cp-sat": "ortools.sat.python.cp_model"}
# Verification of 5ab95bb: a count of 10**160 runs overflowed the Wilson bound's floats.
MAX_TRIALS = bench.MAX_RUNS


def configured(name):
    """Whether this checkout configures solver `name` (bench's configuration tables)."""
    return name in bench.ASSIGNMENT_CONFIGURATIONS or name in bench.SCHEDULE_CONFIGURATIONS


def runs_here(name):
    """Whether solver `name` can run on this host: this checkout configures it, and its
    optional package, if it needs one, imports. Review of a50df05: a name this checkout does
    not know was reported as runnable."""
    if not configured(name):
        return False
    module = NEEDS.get(name)
    if module is None:
        return True
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True


class PortfolioError(ValueError):
    """A candidate record or a policy setting the selector refuses."""


def _finite(value, name, minimum=0.0, maximum=math.inf):
    # Re-review of the fixes: math.isfinite converts an int to a float first, so a JSON
    # integer past the float range raised OverflowError (a traceback from `select`).
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PortfolioError(f"{name} must be a finite number")
    try:
        number = float(value)
    except OverflowError:
        raise PortfolioError(f"{name} must be a finite number") from None
    if not math.isfinite(number):
        raise PortfolioError(f"{name} must be a finite number")
    if not minimum <= value <= maximum:
        raise PortfolioError(f"{name} must be in [{minimum}, {maximum}]")
    return number


@dataclass(frozen=True)
class SolverCandidate:
    name: str
    family: str
    available: bool
    trials: int
    feasible: int
    mean_gap: float  # mean relative gap to a proven optimum; None when no optimum was known
    p95_ms: float
    cost_usd: float
    evidence: str
    refused: int = 0  # instances of the suite the solver declined (too large for it)

    def __post_init__(self):
        if not isinstance(self.name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9+._-]{0,63}", self.name):
            raise PortfolioError("candidate name must be a short lowercase identifier")
        if self.family not in FAMILIES:
            raise PortfolioError(f"family must be one of {FAMILIES}")
        if type(self.available) is not bool:
            raise PortfolioError("available must be true or false")
        if type(self.trials) is not int or type(self.feasible) is not int \
                or not 0 <= self.feasible <= self.trials <= MAX_TRIALS:
            raise PortfolioError(f"trials and feasible must be integers with 0 <= feasible <= trials <= {MAX_TRIALS}")
        if type(self.refused) is not int or not 0 <= self.refused <= MAX_TRIALS:
            raise PortfolioError(f"refused must be an integer from 0 to {MAX_TRIALS}")
        if self.mean_gap is not None:
            _finite(self.mean_gap, "mean_gap")
        _finite(self.p95_ms, "p95_ms")
        _finite(self.cost_usd, "cost_usd")
        if not isinstance(self.evidence, str) or not DIGEST.fullmatch(self.evidence):
            raise PortfolioError("evidence must be the SHA-256 of the benchmark record")


def wilson_lower(successes, trials, z=1.96):
    """Lower end of the Wilson score interval for a success rate (0 when there are no trials)."""
    if type(successes) is not int or type(trials) is not int or not 0 <= successes <= trials <= MAX_TRIALS:
        raise PortfolioError(f"successes and trials must be integers with 0 <= successes <= trials <= {MAX_TRIALS}")
    _finite(z, "z", 0.0, 10.0)
    if trials == 0:
        return 0.0
    rate = successes / trials
    denominator = 1 + z * z / trials
    centre = rate + z * z / (2 * trials)
    margin = z * math.sqrt(rate * (1 - rate) / trials + z * z / (4 * trials * trials))
    return max(0.0, (centre - margin) / denominator)


def select_solver(candidates, *, max_ms, max_cost_usd=0.0, min_feasibility=0.9, min_trials=10,
                  z=1.96, allow_hardware=False):
    """Rank the admissible candidates; `selected` is the first, or None.

    Admissible: available; refused no instance of the suite; at least `min_trials` measured trials; the Wilson lower
    bound of the feasible rate is at least `min_feasibility`; p95 time within
    `max_ms`; cost within `max_cost_usd`; and not quantum hardware unless
    `allow_hardware` (which needs the owner's authorisation). Ranking: mean gap
    (unknown last), then p95 time, then cost, then name.
    """
    _finite(max_ms, "max_ms")
    _finite(max_cost_usd, "max_cost_usd")
    _finite(min_feasibility, "min_feasibility", 0.0, 1.0)
    _finite(z, "z", 0.0, 10.0)
    if type(min_trials) is not int or min_trials < 1:
        raise PortfolioError("min_trials must be a positive integer")
    # Review of a50df05: an iterator was used up by the name check, so every candidate vanished,
    # and a non-candidate raised AttributeError before the type check could refuse it.
    candidates = list(candidates)
    if not all(isinstance(candidate, SolverCandidate) for candidate in candidates):
        raise PortfolioError("candidates must be SolverCandidate records")
    names = [candidate.name for candidate in candidates]
    if len(set(names)) != len(names):
        raise PortfolioError("candidate names must be distinct")
    rejected, admitted = {}, []
    for candidate in candidates:
        lower = wilson_lower(candidate.feasible, candidate.trials, z)
        if not candidate.available:
            rejected[candidate.name] = "not available on this host"
        elif candidate.refused:
            rejected[candidate.name] = f"refused {candidate.refused} instances of the suite"
        elif candidate.family == "quantum-hardware" and not allow_hardware:
            rejected[candidate.name] = "quantum hardware needs the owner's authorisation"
        elif candidate.trials < min_trials:
            rejected[candidate.name] = f"{candidate.trials} measured trials, fewer than {min_trials}"
        elif lower < min_feasibility:
            rejected[candidate.name] = f"feasible-rate lower bound {lower:.3f} below {min_feasibility}"
        elif candidate.p95_ms > max_ms:
            rejected[candidate.name] = f"p95 {candidate.p95_ms:.1f} ms over {max_ms} ms"
        elif candidate.cost_usd > max_cost_usd:
            rejected[candidate.name] = f"cost {candidate.cost_usd} over {max_cost_usd}"
        else:
            admitted.append((candidate, lower))
    admitted.sort(key=lambda row: (math.inf if row[0].mean_gap is None else row[0].mean_gap,
                                   row[0].p95_ms, row[0].cost_usd, row[0].name))
    ranking = [{"name": c.name, "family": c.family, "meanGap": c.mean_gap, "p95Ms": c.p95_ms,
                "feasibleLowerBound": round(lower, 6), "trials": c.trials} for c, lower in admitted]
    return {"policy": POLICY, "selected": ranking[0]["name"] if ranking else None,
            "ranking": ranking, "rejected": dict(sorted(rejected.items()))}


def _suite(record, suite):
    """The one entry of `record` for `suite`, after checking the schema."""
    if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA:
        raise PortfolioError(f"not a FIQR benchmark record of schema {RECORD_SCHEMA}")
    suites = record.get("suites")
    rows = [row for row in suites if isinstance(row, dict) and row.get("suite") == suite] \
        if isinstance(suites, list) else []
    if len(rows) != 1 or not isinstance(rows[0].get("solvers"), dict):
        raise PortfolioError(f"the record has no single suite {suite!r}")
    return rows[0]


def candidates_from_evidence(record, digest, suite, available=None):
    """Candidates from one suite of a benchmark record (see `bench.run`).

    `digest` is the SHA-256 of the record's bytes. A solver is available when the
    record measured it, this checkout configures it, it can run here (`runs_here`), and,
    when `available` is given, `available` names it: the set narrows, never widens.
    The recording host's own packages say nothing about this one.
    """
    return candidates_from_suite(_suite(record, suite), digest, available)


def candidates_from_suite(entry, digest, available=None):
    """Candidates from one suite entry of a record, as `candidates_from_evidence` gives them.

    Verification of 4b29f85: `bench.check_record` looked each suite up by name, and each lookup
    scanned every suite, so a 4 MiB record of 58,871 suites took about 3 minutes. It now passes
    each entry here once.
    """
    suite = entry.get("suite")
    result = []
    for name, stats in sorted(entry["solvers"].items()):
        try:
            # Re-review of the fixes: `available` cannot admit a name this checkout does not
            # configure. Verification of 5ab95bb: nor one that cannot run here (cp-sat without
            # OR-Tools). `runs_here` is False for both.
            usable = stats["status"] != "unavailable" and runs_here(name) \
                and (available is None or name in available)
            gap, wall = stats.get("gap"), stats.get("wallMs")
            result.append(SolverCandidate(
                name=name, family=stats["family"], available=usable, trials=stats["runs"],
                feasible=stats["feasible"], mean_gap=gap["mean"] if gap else None,
                p95_ms=wall["p95"] if wall else 0.0, cost_usd=stats["costUsd"], evidence=digest,
                refused=stats["refusedRuns"]))
        except (KeyError, TypeError, AttributeError) as exc:
            raise PortfolioError(f"suite {suite!r}, solver {name!r}: malformed statistics ({exc!r})") from None
        except PortfolioError as exc:
            # Verification of 5e86870 (EV10-05): the candidate's own refusals (a negative mean
            # gap, an unknown family) named no suite or solver.
            raise PortfolioError(f"suite {suite!r}, solver {name!r}: {exc}") from None
    return result


def recorded_configurations(record, suite, names):
    """For each of `names`, the parameters `record` measured it with in `suite`, and whether
    the source digests the record states match this checkout.

    A record made from other sources may have measured other configurations. A match does not
    authenticate the record: its bytes are named only by their SHA-256, so an edited record can
    state any digests and any parameters. Re-record (`bench`) to measure this checkout.
    """
    solvers = _suite(record, suite)["solvers"]
    try:
        params = {name: solvers[name].get("params") for name in names}
    except (KeyError, TypeError, AttributeError) as exc:
        raise PortfolioError(f"suite {suite!r}: malformed statistics ({exc!r})") from None
    return params, record.get("sources") == bench.source_digests()
