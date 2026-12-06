"""Classical and quantum-inspired solvers for the engine-assignment problem.

Every solver here is classical code on a CPU. Families:

- `classical-exact`: exhaustive enumeration, a proof of optimality (or infeasibility).
- `classical-heuristic`: regret greedy, then local search.
- `quantum-inspired`: simulated annealing, parallel tempering and simulated
  quantum annealing (path-integral Monte Carlo) over the QUBO. They borrow ideas
  from physics. None runs on, or stands in for, quantum hardware.

Each answer is decoded and judged by `problem.evaluate`. A sample that breaks
any rule is counted as infeasible and never repaired silently.
"""

import math
import sys
import random

from engineering_os.fiqr.problem import ProblemError, exhaustive, judge
from engineering_os.fiqr.qubo import Formulation

FAMILIES = ("classical-exact", "classical-heuristic", "quantum-inspired", "quantum-simulation", "quantum-hardware")


NOT_ONE_HOT = "not one-hot"  # a QUBO sample with an item on no engine or on several


def _decoded(form, bits):
    assignment, _ = form.decode(bits)
    return NOT_ONE_HOT if assignment is None else assignment


def _rejections(verdict):
    """The kinds of rule a rejected sample broke, once each.

    Review of a50df05: the kinds come from the validator's `rules`, not from words in the
    violation text, which embeds item and engine names (an item named `budget-review`).
    """
    return set(verdict["rules"]) or {"other"}


def _result(name, family, problem, candidates, seed, params, details=None, proved=False, weights=None):
    """Pick the best feasible candidate assignment; never trust a solver's own verdict.

    A candidate is an assignment, NOT_ONE_HOT for a QUBO sample that did not decode
    to one, or `None` when a method found no assignment. `weights`, if given, is the
    number of samples each candidate stands for (the shots of one QAOA bit string);
    `samples`, `feasibleSamples` and `rejected` all count samples. `rejected` counts
    the samples that broke each kind of rule; a sample can break several. Objectives
    are compared exactly, and the first of several equal bests is kept.
    """
    candidates = list(candidates)
    weights = [1] * len(candidates) if weights is None else list(weights)
    if len(weights) != len(candidates) or any(type(weight) is not int or weight < 1 for weight in weights):
        raise ValueError("weights must be one positive integer per candidate")
    best, best_value, best_units, feasible, judged = None, None, None, 0, 0
    rejected = {}
    for assignment, weight in zip(candidates, weights):
        judged += weight
        if assignment is None or assignment == NOT_ONE_HOT:
            kinds = set() if proved else {"no assignment" if assignment is None else NOT_ONE_HOT}
        else:
            verdict, units = judge(problem, assignment)
            if verdict["feasible"]:
                feasible += weight
                if best_units is None or units < best_units:
                    best, best_value, best_units = dict(assignment), verdict["objective"], units
                continue
            kinds = _rejections(verdict)
        for kind in kinds:
            rejected[kind] = rejected.get(kind, 0) + weight
    if best is None:
        status = "infeasible" if proved else "no-feasible-sample"
    else:
        status = "optimal" if proved else "feasible"
    return {"solver": name, "family": family, "status": status, "assignment": best,
            "objective": best_value, "samples": judged, "feasibleSamples": feasible,
            "rejected": dict(sorted(rejected.items())), "seed": seed, "params": params, "details": details or {}}


def solve_exhaustive(problem, seed=None, limit=None):
    kwargs = {} if limit is None else {"limit": limit}
    best, _, tried = exhaustive(problem, **kwargs)
    return _result("exhaustive", "classical-exact", problem, [best] if best else [None], seed,
                   {}, {"assignmentsTried": tried}, proved=True)


def _greedy(problem):
    """Max-regret greedy. Costs, spend and the budget are the problem's exact integers."""
    exact = problem.exact
    counts = {engine: 0 for engine in problem.engines}
    assignment, spend = {}, 0

    def regret(item):
        costs = sorted(exact.cost[(item, e)] for e in problem.eligible(item))
        return (costs[1] - costs[0]) if len(costs) > 1 else math.inf

    order = sorted(problem.items, key=lambda item: (-regret(item), item))
    cheapest = {item: min(exact.spend.get((item, e), 0) for e in problem.eligible(item)) for item in problem.items}
    for position, item in enumerate(order):
        rest = sum(cheapest[other] for other in order[position + 1:])
        options = []
        for engine in problem.eligible(item):
            if counts[engine] >= problem.capacity.get(engine, len(problem.items)):
                continue
            if any(assignment.get(other) == engine for pair in problem.separate if item in pair
                   for other in pair if other != item):
                continue
            cost = exact.spend.get((item, engine), 0)
            if exact.budget is not None and spend + cost + rest > exact.budget:
                continue
            delta = exact.cost[(item, engine)] + exact.load_weight * (2 * counts[engine] + 1)
            options.append((delta, engine))
        if not options:
            return None
        _, engine = min(options)
        assignment[item] = engine
        counts[engine] += 1
        spend += exact.spend.get((item, engine), 0)
    return assignment


def _improve(problem, assignment, limit=10_000):
    """Best-improvement local search over single moves and pairwise swaps, feasible moves only."""
    current = dict(assignment)
    value = judge(problem, current)[1]
    steps = 0
    while steps < limit:
        best_move, best_value = None, value
        for item in problem.items:
            for engine in problem.eligible(item):
                if engine == current[item]:
                    continue
                trial = dict(current)
                trial[item] = engine
                verdict, units = judge(problem, trial)
                if verdict["feasible"] and units < best_value:
                    best_move, best_value = trial, units
        for index, left in enumerate(problem.items):
            for right in problem.items[index + 1:]:
                a, b = current[left], current[right]
                if a == b or (left, b) not in problem.cost or (right, a) not in problem.cost:
                    continue
                trial = dict(current)
                trial[left], trial[right] = b, a
                verdict, units = judge(problem, trial)
                if verdict["feasible"] and units < best_value:
                    best_move, best_value = trial, units
        if best_move is None:
            break
        current, value = best_move, best_value
        steps += 1
    return current, steps


def solve_greedy(problem, seed=None):
    assignment = _greedy(problem)
    return _result("greedy", "classical-heuristic", problem, [assignment], seed, {"order": "max-regret"})


def solve_local_search(problem, seed=None):
    start = _greedy(problem)
    if start is None:
        return _result("greedy+local-search", "classical-heuristic", problem, [None], seed, {"moves": "reassign, swap"})
    improved, steps = _improve(problem, start)
    return _result("greedy+local-search", "classical-heuristic", problem, [start, improved], seed,
                   {"moves": "reassign, swap"}, {"improvingSteps": steps})


def _temperatures(form, hot=None, cold=None):
    costs = [abs(v) for v in form.problem.cost.values() if v] or [1.0]
    hot = form.penalty if hot is None else hot
    cold = max(0.01 * (sum(costs) / len(costs)) if cold is None else cold, 1e-9)
    # Verification of 5e86870 (SOL-R10-2): annealing and tempering step geometrically between
    # these, so a ratio outside the float range made temperatures 0 (ZeroDivisionError) or inf
    # (a tiny or subnormal penalty, or a penalty near the QUBO's limit over a tiny cost).
    # Verification of 79a47a0 (SOL-R11-1): requiring each ratio to be at least the smallest normal
    # float refused ladders whose temperatures are all normal floats. Annealing computes cold / hot
    # and tempering hot / cold, so both must be finite; then neither is 0, every temperature lies
    # between hot and cold, and with hot a normal float every inverse is finite.
    # Verification of ed80f0c (SOL-R12-3): a subnormal penalty can have a finite inverse, so its
    # ladder need not leave the float range; it is refused for being subnormal, and says so.
    if not hot >= sys.float_info.min:
        raise ProblemError(f"the penalty {hot!r} is below the smallest normal float, {sys.float_info.min!r}: "
                           "annealing and tempering use it as a temperature, and need it normal")
    if not (math.isfinite(hot / cold) and math.isfinite(cold / hot)):
        raise ProblemError(f"the penalty {hot!r} and the cold temperature {cold!r} give a temperature "
                           "ladder outside the float range: each divided by the other must be finite")
    return hot, cold


def _positive(name, value, least=1):
    """Verification of ed80f0c (SOL-R12-4): tempering with no sweeps decoded no bits and raised
    TypeError, and annealing with no restarts reported an energy of inf, which JSON cannot hold.

    Verification of 63d89e4 (SOLR13-3): only a plain int is read, as for SQA's slices and QAOA's
    depth: a bool, a float, or an integer of another type such as numpy's or an int subclass is
    refused, and the message says so. The result echoes the value, and JSON cannot hold numpy's."""
    if type(value) is not int or value < least:
        raise ProblemError(f"{name} must be a plain int of at least {least}")


class _Chain:
    """One Metropolis chain over QUBO bits, with incrementally maintained local fields."""

    def __init__(self, qubo, neighbours, rng, bits=None):
        self.q, self.nb, self.rng = qubo, neighbours, rng
        self.bits = bits[:] if bits else [rng.randint(0, 1) for _ in range(qubo.n)]
        self.field = [qubo.linear[i] + sum(v for j, v in neighbours[i] if self.bits[j]) for i in range(qubo.n)]
        self.energy = qubo.energy(self.bits)

    def flip(self, i):
        change = 1 - 2 * self.bits[i]
        self.energy += change * self.field[i]
        self.bits[i] ^= 1
        for j, value in self.nb[i]:
            self.field[j] += change * value

    def sweep(self, temperature):
        order = list(range(self.q.n))
        self.rng.shuffle(order)
        for i in order:
            delta = (1 - 2 * self.bits[i]) * self.field[i]
            if delta <= 0 or self.rng.random() < math.exp(-delta / temperature):
                self.flip(i)

    def quench(self):
        improved = True
        while improved:
            improved = False
            for i in range(self.q.n):
                if (1 - 2 * self.bits[i]) * self.field[i] < -1e-12:
                    self.flip(i)
                    improved = True


def solve_annealing(problem, seed=0, sweeps=300, restarts=8, penalty=None):
    _positive("sweeps", sweeps)
    _positive("restarts", restarts)
    form = Formulation(problem, penalty)
    rng = random.Random(seed)
    neighbours = form.qubo.neighbours()
    hot, cold = _temperatures(form)
    candidates, best_energy = [], math.inf
    for _ in range(restarts):
        chain = _Chain(form.qubo, neighbours, rng)
        for step in range(sweeps):
            fraction = step / max(1, sweeps - 1)
            chain.sweep(hot * (cold / hot) ** fraction)
        chain.quench()
        best_energy = min(best_energy, form.qubo.energy(chain.bits))
        candidates.append(_decoded(form, chain.bits))
    return _result("simulated-annealing", "quantum-inspired", problem, candidates, seed,
                   {"sweeps": sweeps, "restarts": restarts, "hot": hot, "cold": cold, "schedule": "geometric"},
                   {"qubo": form.describe(), "bestEnergy": best_energy})


def solve_tempering(problem, seed=0, sweeps=300, replicas=8, penalty=None):
    _positive("sweeps", sweeps)
    _positive("replicas", replicas)
    form = Formulation(problem, penalty)
    rng = random.Random(seed)
    neighbours = form.qubo.neighbours()
    hot, cold = _temperatures(form)
    temps = [cold * (hot / cold) ** (k / max(1, replicas - 1)) for k in range(replicas)]
    chains = [_Chain(form.qubo, neighbours, rng) for _ in temps]
    swaps = accepted = 0
    best_bits, best_energy = None, math.inf
    for _ in range(sweeps):
        for chain, temperature in zip(chains, temps):
            chain.sweep(temperature)
            if chain.energy < best_energy:
                best_bits, best_energy = chain.bits[:], chain.energy
        for k in range(replicas - 1):
            swaps += 1
            a, b = chains[k], chains[k + 1]
            exponent = (1.0 / temps[k] - 1.0 / temps[k + 1]) * (a.energy - b.energy)
            if exponent >= 0 or rng.random() < math.exp(exponent):
                chains[k], chains[k + 1] = b, a
                accepted += 1
    candidates = []
    for chain in chains:
        chain.quench()
        candidates.append(_decoded(form, chain.bits))
    candidates.append(_decoded(form, best_bits))
    return _result("parallel-tempering", "quantum-inspired", problem, candidates, seed,
                   {"sweeps": sweeps, "replicas": replicas, "hot": hot, "cold": cold},
                   {"qubo": form.describe(), "swapAcceptance": accepted / swaps if swaps else None,
                    "bestEnergy": min(form.qubo.energy(bits) for bits in [best_bits] + [c.bits for c in chains])})


def trotter_coupling(gamma, temperature, slices):
    """Coupling between neighbouring Trotter slices when each slice carries H/P at `temperature`.

    With P slices, exp(-H/T + (gamma/T) sum sigma_x) becomes P classical copies coupled by
    J = -(T/2) ln tanh(gamma / (P T)). Martonak, Santoro and Tosatti (2002) write the same
    chain as the full H at temperature P T, where the coupling is P times larger; mixing
    the two conventions makes the slices P times too stiff. For one free spin the chain
    reproduces Tr exp((gamma/T) sigma_x) = 2 cosh(gamma/T) exactly, for any P.

    Verification of d1cad33 (SOLR14-02): gamma / (P T) underflowed to 0 when the field was tiny next
    to P T (or P T overflowed), and ln tanh of it raised ValueError, though the coupling, close to
    -(T/2) ln(gamma / (P T)), is finite. Below 1e-8, tanh x equals x to double precision, so there
    ln tanh x is taken as ln gamma - ln P - ln T, which nothing underflows. The result is inf only
    when the coupling itself leaves the float range.
    """
    gamma, temperature = float(gamma), float(temperature)
    ratio = gamma / (slices * temperature)
    if ratio < 1e-8:
        return -0.5 * temperature * (math.log(gamma) - math.log(slices) - math.log(temperature))
    return -0.5 * temperature * math.log(math.tanh(ratio))


def _fields(gamma_start, gamma_end, sweeps):
    """The transverse field at each sweep, geometric from gamma_start to gamma_end.

    Verification of d1cad33 (SOLR14-02): gamma_end / gamma_start underflowed to 0.0 or overflowed to
    inf when the two were far apart, so a run was refused at a field of 0.0 its schedule never
    reaches, or ran at a field of inf. Where that ratio is not a normal float, each field is taken in
    the log domain. The first and last fields are the two ends exactly, and every field lies between
    them."""
    low, high = min(gamma_start, gamma_end), max(gamma_start, gamma_end)
    ratio = gamma_end / gamma_start
    normal = sys.float_info.min <= ratio <= sys.float_info.max
    start, end = math.log(gamma_start), math.log(gamma_end)
    for step in range(sweeps):
        if step == 0 or step == sweeps - 1:
            yield gamma_start if step == 0 else gamma_end
            continue
        fraction = step / (sweeps - 1)
        if normal:
            gamma = gamma_start * ratio ** fraction
        else:
            try:
                gamma = math.exp(start + fraction * (end - start))
            except OverflowError:
                gamma = high
        yield min(max(gamma, low), high)


def solve_sqa(problem, seed=0, sweeps=300, slices=16, temperature=0.02, gamma_start=3.0,
              gamma_end=1e-3, penalty=None):
    """Simulated quantum annealing: a classical path-integral Monte Carlo of a transverse-field Ising model.

    Couplings are divided by the largest |h| or |J| first, so `temperature` and the
    field are on a scale of 1. Each Trotter slice is quenched and read out at the end.
    It needs at least two slices: with one, the slice would be its own neighbour.
    """
    # Review of a50df05: with slices=1, spins[k-1] and spins[(k+1) % slices] are the row being
    # updated, which coupled every spin to itself and added 4J to every proposed flip.
    _positive("slices", slices, 2)
    _positive("sweeps", sweeps)
    # Verification of 63d89e4 (SOLR13-4): a temperature or field of 0, a negative one or NaN raised
    # ZeroDivisionError, TypeError or ValueError, or returned a result JSON cannot hold. Each must be a
    # positive finite int or float (the result echoes it), and so must the coupling between slices at
    # every step.
    # Verification of d1cad33 (SOLR14-01): an int past the float range passed that check and raised
    # OverflowError, or ValueError while its refusal was written. Each must now lie within the float
    # range, and is read as a float. SOLR14-06: the couplings were computed and stored, one per sweep,
    # before the problem and penalty were checked; they are now checked after, one at a time.
    for name, value in (("temperature", temperature), ("gamma_start", gamma_start), ("gamma_end", gamma_end)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= sys.float_info.max:
            raise ProblemError(f"{name} must be a positive int or float within the float range")
    form = Formulation(problem, penalty)
    heat, start, end = float(temperature), float(gamma_start), float(gamma_end)
    for gamma in _fields(start, end, sweeps):
        if not math.isfinite(trotter_coupling(gamma, heat, slices)):
            raise ProblemError(f"the field {gamma!r} over {slices} slices at the temperature {temperature!r} "
                               "gives a coupling between slices outside the float range")
    rng = random.Random(seed)
    h, J, _ = form.qubo.ising()
    n = form.qubo.n
    norm = max([abs(v) for v in h] + [abs(v) for v in J.values()] + [1e-12])
    h = [v / norm for v in h]
    links = [[] for _ in range(n)]
    for (i, j), value in J.items():
        links[i].append((j, value / norm))
        links[j].append((i, value / norm))
    spins = [[rng.choice((-1, 1)) for _ in range(n)] for _ in range(slices)]
    for gamma in _fields(start, end, sweeps):
        coupling = trotter_coupling(gamma, heat, slices)
        for k in range(slices):
            row, before, after = spins[k], spins[k - 1], spins[(k + 1) % slices]
            for i in rng.sample(range(n), n):
                s = row[i]
                local = h[i] + sum(value * row[j] for j, value in links[i])
                delta = (-2.0 * s * local) / slices + 2.0 * coupling * s * (before[i] + after[i])
                if delta <= 0 or rng.random() < math.exp(-delta / heat):
                    row[i] = -s
    neighbours = form.qubo.neighbours()
    candidates, energies = [], []
    for row in spins:
        chain = _Chain(form.qubo, neighbours, rng, bits=[1 if s < 0 else 0 for s in row])
        chain.quench()
        energies.append(form.qubo.energy(chain.bits))
        candidates.append(_decoded(form, chain.bits))
    return _result("simulated-quantum-annealing", "quantum-inspired", problem, candidates, seed,
                   {"sweeps": sweeps, "slices": slices, "temperature": temperature,
                    "gammaStart": gamma_start, "gammaEnd": gamma_end, "readout": "every slice, quenched"},
                   {"qubo": form.describe(), "bestEnergy": min(energies)})


SOLVERS = {
    "exhaustive": solve_exhaustive,
    "greedy": solve_greedy,
    "greedy+local-search": solve_local_search,
    "simulated-annealing": solve_annealing,
    "parallel-tempering": solve_tempering,
    "simulated-quantum-annealing": solve_sqa,
}
