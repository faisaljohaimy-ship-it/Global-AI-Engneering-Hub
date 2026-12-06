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

Every number is a float of magnitude at most MAX_VALUE, read as the decimal it prints
as (`contract.exact_money`, the rule schedules use for money), so 0.1 + 0.2 is exactly
0.3, the sum a person writing those decimals means. The problem holds each number as an
integer over one common denominator, so the budget test, objective comparisons and the
exhaustive optimum are exact; the objective and spend a verdict reports are the exact
values rounded once to the nearest float.
"""

import itertools
import math
import random
from dataclasses import dataclass, field

from engineering_os.fiqr.contract import exact_money

MAX_ITEMS = 64
MAX_ENGINES = 16
MAX_EXACT = 2_000_000
MAX_VALUE = 1e15  # costs, spend, budget and the load weight; 64 items keep every sum far from overflow
RULES = ("other", "unassigned", "unauthorised", "quota", "separation", "budget")


class ProblemError(ValueError):
    """A problem definition the model refuses."""


def _finite(value, name, minimum=None):
    # Review of a50df05: the range is compared before an int becomes a float, so a huge
    # JSON integer is refused here instead of raising OverflowError.
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or (isinstance(value, float) and not math.isfinite(value)) or not -MAX_VALUE <= value <= MAX_VALUE:
        raise ProblemError(f"{name} must be a finite number of magnitude at most {MAX_VALUE:g}")
    if minimum is not None and value < minimum:
        raise ProblemError(f"{name} must be at least {minimum}")
    return float(value)


def _name(value, what):
    if not isinstance(value, str) or not value or len(value) > 80 or any(ord(c) < 33 for c in value):
        raise ProblemError(f"invalid {what} name")
    return value


def _pair(value):
    return isinstance(value, tuple) and len(value) == 2 and all(isinstance(name, str) for name in value)


def _decimal(units, denominator):
    """`units / denominator` written as an exact decimal. Every value here is a decimal that a
    float prints as, so the denominator has no prime factor but 2 and 5."""
    sign, units = ("-" if units < 0 else ""), abs(units)
    twos = fives = 0
    rest = denominator
    while rest % 2 == 0:
        rest, twos = rest // 2, twos + 1
    while rest % 5 == 0:
        rest, fives = rest // 5, fives + 1
    if rest != 1:
        raise ValueError("not a decimal denominator")
    places = max(twos, fives)
    digits = str(units * 10 ** places // denominator).rjust(places + 1, "0")
    whole, fraction = digits[:len(digits) - places], digits[len(digits) - places:].rstrip("0")
    return f"{sign}{whole}.{fraction or '0'}"


@dataclass(frozen=True)
class _Exact:
    denominator: int
    cost: dict
    spend: dict
    budget: int
    load_weight: int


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
            if not _pair(pair) or pair[0] not in items or pair[1] not in engines:
                raise ProblemError(f"cost names an unknown pair {pair!r}")
            cost[pair] = _finite(value, f"cost{pair}")
        for item in items:
            if not any((item, engine) in cost for engine in engines):
                raise ProblemError(f"item {item} has no eligible engine")
        spend = {}
        if not isinstance(self.spend or {}, dict):
            raise ProblemError("spend maps eligible (item, engine) pairs to numbers")
        for pair, value in (self.spend or {}).items():
            if not _pair(pair) or pair not in cost:
                raise ProblemError(f"spend names an ineligible pair {pair!r}")
            spend[pair] = _finite(value, f"spend{pair}", 0)
        capacity = {}
        if not isinstance(self.capacity or {}, dict):
            raise ProblemError("capacity maps engines to integers")
        for engine, value in (self.capacity or {}).items():
            if not isinstance(engine, str) or engine not in engines or type(value) is not int or not 0 <= value <= len(items):
                raise ProblemError(f"capacity of {engine!r} must be an integer in [0, {len(items)}]")
            capacity[engine] = value
        separate = []
        for pair in self.separate:
            # Review of a50df05: names are checked to be strings before set() hashes them.
            if not _pair(pair) or pair[0] == pair[1] or not set(pair) <= set(items):
                raise ProblemError(f"separated pair {pair!r} must name two different items")
            separate.append(tuple(sorted(pair)))
        if len(set(separate)) != len(separate):
            raise ProblemError("duplicate separated pair")
        budget = None if self.budget is None else _finite(self.budget, "budget", 0)
        # Codex review of 09c9e17: only an empty spend table was refused, and a missing spend counts as 0,
        # so with a budget a pair left out of the table looked free and was returned as optimal. With a
        # budget, every eligible pair needs its spend; an explicit 0 is a spend.
        if budget is not None and any(pair not in spend for pair in cost):
            raise ProblemError("a budget needs the spend of each pair")
        object.__setattr__(self, "items", items)
        object.__setattr__(self, "engines", engines)
        object.__setattr__(self, "cost", cost)
        object.__setattr__(self, "spend", spend)
        object.__setattr__(self, "capacity", capacity)
        object.__setattr__(self, "separate", tuple(sorted(separate)))
        object.__setattr__(self, "budget", budget)
        object.__setattr__(self, "load_weight", _finite(self.load_weight, "load_weight", 0))
        # Review of a50df05: exact integers over one common denominator. Re-review of the fixes:
        # each number is the decimal it prints as, not its binary value, so money that adds up
        # to the budget in decimals (0.1 + 0.2 against 0.3) is within it.
        values = [*cost.values(), *spend.values(), self.load_weight] + ([] if budget is None else [budget])
        denominator = math.lcm(*(exact_money(value).denominator for value in values))

        def units(value):
            exact = exact_money(value)
            return exact.numerator * (denominator // exact.denominator)
        object.__setattr__(self, "_exact", _Exact(
            denominator, {pair: units(value) for pair, value in cost.items()},
            {pair: units(value) for pair, value in spend.items()},
            None if budget is None else units(budget), units(self.load_weight)))

    @property
    def exact(self):
        """The problem's numbers, each read as the decimal it prints as, as integers over `exact.denominator`."""
        return self._exact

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
                # Review of a50df05: names are checked to be strings before the pair is hashed.
                if not isinstance(row, list) or len(row) != 3 or not all(isinstance(text, str) for text in row[:2]):
                    raise ProblemError(f"{name} is a list of [item, engine, value] rows")
                if (row[0], row[1]) in result:
                    raise ProblemError(f"{name} repeats a pair")
                result[(row[0], row[1])] = row[2]
            return result

        items, engines = data["items"], data["engines"]
        if not isinstance(items, list) or not isinstance(engines, list):
            raise ProblemError("items and engines are lists")
        separate = data.get("separate", [])
        if not isinstance(separate, list) or not all(isinstance(pair, list) and len(pair) == 2
                                                     and all(isinstance(name, str) for name in pair) for pair in separate):
            raise ProblemError("separate is a list of [item, item] pairs")
        capacity = data.get("capacity", {})
        if not isinstance(capacity, dict):
            raise ProblemError("capacity maps engines to integers")
        return cls(items=tuple(items), engines=tuple(engines), cost=table(data["cost"], "cost"),
                   spend=table(data.get("spend", []), "spend"), capacity=capacity,
                   separate=tuple(tuple(pair) for pair in separate), budget=data.get("budget"),
                   load_weight=data.get("loadWeight", 0.0))


def objective(problem, assignment):
    """The objective of a complete assignment of eligible pairs (feasibility aside), rounded once."""
    return _objective_units(problem, assignment) / problem.exact.denominator


def _objective_units(problem, assignment):
    exact = problem.exact
    counts = {engine: 0 for engine in problem.engines}
    total = 0
    for item in problem.items:
        engine = assignment[item]
        total += exact.cost[(item, engine)]
        counts[engine] += 1
    return total + exact.load_weight * sum(count * count for count in counts.values())


def judge(problem, assignment):
    """`evaluate`, plus the exact objective as an integer over `problem.exact.denominator`.

    Returns `(verdict, units)`; `units` is None when `verdict["objective"]` is. Solvers compare
    `units`, never the rounded float, so a tie or an improvement is decided exactly.
    """
    violations, rules = [], set()

    def broke(rule, text):
        violations.append(text)
        rules.add(rule)

    def verdict(objective, spend):
        return {"feasible": not violations, "violations": violations, "rules": sorted(rules),
                "objective": objective, "spend": spend}

    if not isinstance(assignment, dict):
        broke("other", "not an assignment")
        return verdict(None, None), None
    extra = sorted(set(assignment) - set(problem.items), key=str)
    if extra:
        broke("other", f"unknown items {extra}")
    complete = True
    for item in problem.items:
        engine = assignment.get(item)
        if engine is None:
            broke("unassigned", f"{item} unassigned")
            complete = False
        elif not isinstance(engine, str) or (item, engine) not in problem.cost:
            broke("unauthorised", f"{item} is not authorised for {engine!r}")
            complete = False
    if not complete:
        return verdict(None, None), None
    exact = problem.exact
    counts = {engine: 0 for engine in problem.engines}
    for item in problem.items:
        counts[assignment[item]] += 1
    for engine, limit in problem.capacity.items():
        if counts[engine] > limit:
            broke("quota", f"{engine} takes {counts[engine]} items, quota {limit}")
    for left, right in problem.separate:
        if assignment[left] == assignment[right]:
            broke("separation", f"{left} and {right} share {assignment[left]}")
    spent = sum(exact.spend.get((item, assignment[item]), 0) for item in problem.items)
    spend = spent / exact.denominator
    if exact.budget is not None and spent > exact.budget:
        # Verification of 5ab95bb: floats printed "spend 1.0 exceeds budget 1.0" for an exact
        # excess of 1e-16; the message gives the exact decimal values that were compared.
        broke("budget", f"spend {_decimal(spent, exact.denominator)} exceeds budget "
                        f"{_decimal(exact.budget, exact.denominator)}")
    units = _objective_units(problem, assignment)
    return verdict(units / exact.denominator, spend), units


def evaluate(problem, assignment):
    """Judge an answer: `{"feasible", "violations", "rules", "objective", "spend"}`.

    `rules` names each kind of rule the answer broke (see RULES), once. `objective` is
    None unless every item has exactly one eligible engine. The budget test is exact.
    """
    return judge(problem, assignment)[0]


def exhaustive(problem, limit=MAX_EXACT):
    """The proven optimum by enumeration: `(assignment or None, objective or None, tried)`.

    Objectives are compared exactly, and the first of several equal optima is kept.
    Refuses problems with more than `limit` complete assignments.
    """
    if problem.size() > limit:
        raise ProblemError(f"{problem.size()} assignments exceed the exhaustive limit {limit}")
    choices = [problem.eligible(item) for item in problem.items]
    best, best_value, best_units, tried = None, None, None, 0
    for combination in itertools.product(*choices):
        tried += 1
        assignment = dict(zip(problem.items, combination))
        verdict, units = judge(problem, assignment)
        if verdict["feasible"] and (best_units is None or units < best_units):
            best, best_value, best_units = assignment, verdict["objective"], units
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
