"""The engine-assignment problem and its one deterministic validator.

Each item (a task or work item) goes to exactly one engine. Hard constraints:

- eligibility: an item may only go to an engine it is authorised for. This is
  the security and authorisation rule, and it is structural: an ineligible pair
  has no variable in any formulation, so no solver can choose it.
- quota: an engine takes at most `capacity[engine]` items;
- separation: the two items of a separated pair (for example a piece of work
  and its review) never share an engine;
- budget: the summed spend of the chosen pairs stays within `budget`.

The objective is the summed pair cost plus `load_weight` times the sum over
engines of the squared item count, which spreads work across engines.

Every solver's answer, whatever produced it, is judged by `evaluate` alone.
"""

import itertools
import math
import random
from dataclasses import dataclass, field

MAX_ITEMS = 64
MAX_ENGINES = 16
MAX_EXACT = 2_000_000


class ProblemError(ValueError):
    """A problem definition the model refuses."""


def _finite(value, name, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ProblemError(f"{name} must be a finite number")
    if minimum is not None and value < minimum:
        raise ProblemError(f"{name} must be at least {minimum}")
    return float(value)


def _name(value, what):
    if not isinstance(value, str) or not value or len(value) > 80 or any(ord(c) < 33 for c in value):
        raise ProblemError(f"invalid {what} name")
    return value


@dataclass(frozen=True)
class AssignmentProblem:
    items: tuple
    engines: tuple
    cost: dict
    spend: dict = field(default_factory=dict)
    capacity: dict = field(default_factory=dict)
    separate: tuple = ()
    budget: float = None
    load_weight: float = 0.0

    def __post_init__(self):
        items = tuple(_name(item, "item") for item in self.items)
        engines = tuple(_name(engine, "engine") for engine in self.engines)
        if not items or len(items) > MAX_ITEMS or len(set(items)) != len(items):
            raise ProblemError(f"items must be 1 to {MAX_ITEMS} distinct names")
        if not engines or len(engines) > MAX_ENGINES or len(set(engines)) != len(engines):
            raise ProblemError(f"engines must be 1 to {MAX_ENGINES} distinct names")
        if not isinstance(self.cost, dict) or not self.cost:
            raise ProblemError("cost maps each eligible (item, engine) pair to a number")
        cost = {}
        for pair, value in self.cost.items():
            if not isinstance(pair, tuple) or len(pair) != 2 or pair[0] not in items or pair[1] not in engines:
                raise ProblemError(f"cost names an unknown pair {pair!r}")
            cost[pair] = _finite(value, f"cost{pair}")
        for item in items:
            if not any((item, engine) in cost for engine in engines):
                raise ProblemError(f"item {item} has no eligible engine")
        spend = {}
        for pair, value in (self.spend or {}).items():
            if pair not in cost:
                raise ProblemError(f"spend names an ineligible pair {pair!r}")
            spend[pair] = _finite(value, f"spend{pair}", 0)
        capacity = {}
        for engine, value in (self.capacity or {}).items():
            if engine not in engines or type(value) is not int or not 0 <= value <= len(items):
                raise ProblemError(f"capacity of {engine!r} must be an integer in [0, {len(items)}]")
            capacity[engine] = value
        separate = []
        for pair in self.separate:
            if not isinstance(pair, tuple) or len(pair) != 2 or pair[0] == pair[1] or not set(pair) <= set(items):
                raise ProblemError(f"separated pair {pair!r} must name two different items")
            separate.append(tuple(sorted(pair)))
        if len(set(separate)) != len(separate):
            raise ProblemError("duplicate separated pair")
        budget = None if self.budget is None else _finite(self.budget, "budget", 0)
        if budget is not None and not spend:
            raise ProblemError("a budget needs the spend of each pair")
        object.__setattr__(self, "items", items)
        object.__setattr__(self, "engines", engines)
        object.__setattr__(self, "cost", cost)
        object.__setattr__(self, "spend", spend)
        object.__setattr__(self, "capacity", capacity)
        object.__setattr__(self, "separate", tuple(sorted(separate)))
        object.__setattr__(self, "budget", budget)
        object.__setattr__(self, "load_weight", _finite(self.load_weight, "load_weight", 0))

    def eligible(self, item):
        return [engine for engine in self.engines if (item, engine) in self.cost]

    def pairs(self):
        """Eligible pairs in a fixed order: items, then engines, in declaration order."""
        return [(item, engine) for item in self.items for engine in self.engines if (item, engine) in self.cost]

    def size(self):
        """The number of complete assignments an exhaustive search would try."""
        return math.prod(len(self.eligible(item)) for item in self.items)

    def to_json(self):
        return {
            "items": list(self.items),
            "engines": list(self.engines),
            "cost": [[i, e, v] for (i, e), v in sorted(self.cost.items())],
            "spend": [[i, e, v] for (i, e), v in sorted(self.spend.items())],
            "capacity": dict(sorted(self.capacity.items())),
            "separate": [list(pair) for pair in self.separate],
            "budget": self.budget,
            "loadWeight": self.load_weight,
        }

    @classmethod
    def from_json(cls, data):
        if not isinstance(data, dict):
            raise ProblemError("a problem is a JSON object")
        known = {"items", "engines", "cost", "spend", "capacity", "separate", "budget", "loadWeight"}
        if set(data) - known or not {"items", "engines", "cost"} <= set(data):
            raise ProblemError(f"problem fields: {sorted(known)}; items, engines and cost are required")

        def table(rows, name):
            if not isinstance(rows, list):
                raise ProblemError(f"{name} is a list of [item, engine, value] rows")
            result = {}
            for row in rows:
                if not isinstance(row, list) or len(row) != 3:
                    raise ProblemError(f"{name} is a list of [item, engine, value] rows")
                if (row[0], row[1]) in result:
                    raise ProblemError(f"{name} repeats a pair")
                result[(row[0], row[1])] = row[2]
            return result

        items, engines = data["items"], data["engines"]
        if not isinstance(items, list) or not isinstance(engines, list):
            raise ProblemError("items and engines are lists")
        separate = data.get("separate", [])
        if not isinstance(separate, list) or not all(isinstance(pair, list) for pair in separate):
            raise ProblemError("separate is a list of [item, item] pairs")
        capacity = data.get("capacity", {})
        if not isinstance(capacity, dict):
            raise ProblemError("capacity maps engines to integers")
        return cls(items=tuple(items), engines=tuple(engines), cost=table(data["cost"], "cost"),
                   spend=table(data.get("spend", []), "spend"), capacity=capacity,
                   separate=tuple(tuple(pair) for pair in separate), budget=data.get("budget"),
                   load_weight=data.get("loadWeight", 0.0))


def objective(problem, assignment):
    """The objective of a complete assignment of eligible pairs (feasibility aside)."""
    counts = {engine: 0 for engine in problem.engines}
    total = 0.0
    for item in problem.items:
        engine = assignment[item]
        total += problem.cost[(item, engine)]
        counts[engine] += 1
    return total + problem.load_weight * sum(count * count for count in counts.values())


def evaluate(problem, assignment):
    """Judge an answer: `{"feasible", "violations", "objective", "spend"}`.

    `objective` is None unless every item has exactly one eligible engine.
    """
    violations = []
    if not isinstance(assignment, dict):
        return {"feasible": False, "violations": ["not an assignment"], "objective": None, "spend": None}
    extra = sorted(set(assignment) - set(problem.items), key=str)
    if extra:
        violations.append(f"unknown items {extra}")
    complete = True
    for item in problem.items:
        engine = assignment.get(item)
        if engine is None:
            violations.append(f"{item} unassigned")
            complete = False
        elif (item, engine) not in problem.cost:
            violations.append(f"{item} is not authorised for {engine}")
            complete = False
    if not complete:
        return {"feasible": False, "violations": violations, "objective": None, "spend": None}
    counts = {engine: 0 for engine in problem.engines}
    for item in problem.items:
        counts[assignment[item]] += 1
    for engine, limit in problem.capacity.items():
        if counts[engine] > limit:
            violations.append(f"{engine} takes {counts[engine]} items, quota {limit}")
    for left, right in problem.separate:
        if assignment[left] == assignment[right]:
            violations.append(f"{left} and {right} share {assignment[left]}")
    spend = math.fsum(problem.spend.get((item, assignment[item]), 0.0) for item in problem.items)
    if problem.budget is not None and spend > problem.budget + 1e-9:
        violations.append(f"spend {spend:.6g} exceeds budget {problem.budget:.6g}")
    return {"feasible": not violations, "violations": violations,
            "objective": objective(problem, assignment), "spend": spend}


def exhaustive(problem, limit=MAX_EXACT):
    """The proven optimum by enumeration: `(assignment or None, objective or None, tried)`.

    Refuses problems with more than `limit` complete assignments.
    """
    if problem.size() > limit:
        raise ProblemError(f"{problem.size()} assignments exceed the exhaustive limit {limit}")
    choices = [problem.eligible(item) for item in problem.items]
    best, best_value, tried = None, None, 0
    for combination in itertools.product(*choices):
        tried += 1
        assignment = dict(zip(problem.items, combination))
        verdict = evaluate(problem, assignment)
        if verdict["feasible"] and (best_value is None or verdict["objective"] < best_value - 1e-12):
            best, best_value = assignment, verdict["objective"]
    return best, best_value, tried


def random_problem(seed, items=6, engines=2, eligibility=0.85, separations=1,
                   quota_slack=1, budget_ratio=None, load_weight=0.5):
    """A seeded synthetic instance for tests and the benchmark lab (never real task data)."""
    rng = random.Random(seed)
    item_names = [f"t{index:02d}" for index in range(items)]
    engine_names = [f"e{index}" for index in range(engines)]
    cost, spend = {}, {}
    for item in item_names:
        allowed = [engine for engine in engine_names if rng.random() < eligibility] or [rng.choice(engine_names)]
        for engine in allowed:
            cost[(item, engine)] = round(rng.uniform(1.0, 10.0), 3)
            spend[(item, engine)] = round(rng.uniform(0.01, 0.50), 4)
    share = -(-items // engines)
    capacity = {engine: min(items, share + quota_slack) for engine in engine_names}
    pairs = list(itertools.combinations(item_names, 2))
    rng.shuffle(pairs)
    separate = tuple(pairs[:separations])
    budget = None
    if budget_ratio is not None:
        cheapest = sum(min(spend[(item, engine)] for engine in engine_names if (item, engine) in spend) for item in item_names)
        budget = round(cheapest * budget_ratio, 4)
    return AssignmentProblem(items=tuple(item_names), engines=tuple(engine_names), cost=cost, spend=spend,
                             capacity=capacity, separate=separate, budget=budget, load_weight=load_weight)
