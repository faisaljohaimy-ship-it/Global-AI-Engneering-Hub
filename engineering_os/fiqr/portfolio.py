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

POLICY = "fiqr.portfolio/1.0.0"
RECORD_SCHEMA = "fiqr.bench/1.1.0"
DIGEST = re.compile(r"[0-9a-f]{64}")
FAMILIES = ("classical-exact", "classical-heuristic", "quantum-inspired", "quantum-simulation", "quantum-hardware")
# Solvers that need an optional package, and the module that must import for them to run.
NEEDS = {"cp-sat": "ortools.sat.python.cp_model"}


def runs_here(name):
    """Whether solver `name` can run on this host: its optional package, if it needs one, imports."""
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
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PortfolioError(f"{name} must be a finite number")
    if not minimum <= value <= maximum:
        raise PortfolioError(f"{name} must be in [{minimum}, {maximum}]")
    return float(value)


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

    def __post_init__(self):
        if not isinstance(self.name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9+._-]{0,63}", self.name):
            raise PortfolioError("candidate name must be a short lowercase identifier")
        if self.family not in FAMILIES:
            raise PortfolioError(f"family must be one of {FAMILIES}")
        if type(self.available) is not bool:
            raise PortfolioError("available must be true or false")
        if type(self.trials) is not int or type(self.feasible) is not int or not 0 <= self.feasible <= self.trials:
            raise PortfolioError("trials and feasible must be integers with 0 <= feasible <= trials")
        if self.mean_gap is not None:
            _finite(self.mean_gap, "mean_gap")
        _finite(self.p95_ms, "p95_ms")
        _finite(self.cost_usd, "cost_usd")
        if not isinstance(self.evidence, str) or not DIGEST.fullmatch(self.evidence):
            raise PortfolioError("evidence must be the SHA-256 of the benchmark record")


def wilson_lower(successes, trials, z=1.96):
    """Lower end of the Wilson score interval for a success rate (0 when there are no trials)."""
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

    Admissible: available; at least `min_trials` measured trials; the Wilson lower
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
    names = [candidate.name for candidate in candidates]
    if len(set(names)) != len(names):
        raise PortfolioError("candidate names must be distinct")
    rejected, admitted = {}, []
    for candidate in candidates:
        if not isinstance(candidate, SolverCandidate):
            raise PortfolioError("candidates must be SolverCandidate records")
        lower = wilson_lower(candidate.feasible, candidate.trials, z)
        if not candidate.available:
            rejected[candidate.name] = "not available on this host"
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


def candidates_from_evidence(record, digest, suite, available=None):
    """Candidates from one suite of a benchmark record (see `bench.run`).

    `digest` is the SHA-256 of the record's bytes. A solver is available when the
    record measured it and it can run here: by default, when `runs_here` says so; or,
    when `available` is given, when it names the solver. The recording host's own
    packages say nothing about this one.
    """
    if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA:
        raise PortfolioError(f"not a FIQR benchmark record of schema {RECORD_SCHEMA}")
    suites = record.get("suites")
    rows = [row for row in suites if isinstance(row, dict) and row.get("suite") == suite] \
        if isinstance(suites, list) else []
    if len(rows) != 1 or not isinstance(rows[0].get("solvers"), dict):
        raise PortfolioError(f"the record has no single suite {suite!r}")
    result = []
    for name, stats in sorted(rows[0]["solvers"].items()):
        try:
            usable = stats["status"] != "unavailable" and (runs_here(name) if available is None else name in available)
            gap, wall = stats.get("gap"), stats.get("wallMs")
            result.append(SolverCandidate(
                name=name, family=stats["family"], available=usable, trials=stats["runs"],
                feasible=stats["feasible"], mean_gap=gap["mean"] if gap else None,
                p95_ms=wall["p95"] if wall else 0.0, cost_usd=stats["costUsd"], evidence=digest))
        except (KeyError, TypeError, AttributeError) as exc:
            raise PortfolioError(f"suite {suite!r}, solver {name!r}: malformed statistics ({exc!r})") from None
    return result
