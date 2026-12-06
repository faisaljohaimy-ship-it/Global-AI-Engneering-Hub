import importlib.util
import itertools
import math
import random
import sys
import decimal
import enum
import json
import unittest
from fractions import Fraction
from unittest import mock

from engineering_os.fiqr import contract, portfolio, qaoa, schedule, solvers
from engineering_os.fiqr import problem as P
from engineering_os.fiqr.qubo import PENALTY_RANGE, Formulation, _slack_weights, brute_minimum

HAS_ORTOOLS = importlib.util.find_spec("ortools") is not None


def every_assignment(problem):
    for combination in itertools.product(*[problem.eligible(item) for item in problem.items]):
        yield dict(zip(problem.items, combination))


BOUND_REASON = "an exact integer sum of the model could exceed CP-SAT's limit of 2**62 - 1"


DOMAIN_REASON = "the model's variable domains, summed, would exceed int64"


def energy_by_definition(form, number):
    """The energy of the bits of `number`, computed from the formulation's definition in Fractions.

    The cost and load terms plus the penalty times the count of broken rules: one-hot as
    (engines - 1)**2, a separated pair on one engine, and (load + slack - limit)**2 per quota.
    """
    problem, lam = form.problem, contract.exact_money(form.penalty)
    on = lambda position: number >> position & 1  # noqa: E731
    energy, broken = Fraction(0), 0
    for pair, position in form.index.items():
        energy += contract.exact_money(problem.cost[pair]) * on(position)
    for engine in problem.engines:
        count = sum(on(form.index[(item, engine)]) for item in problem.items if (item, engine) in form.index)
        energy += contract.exact_money(problem.load_weight) * count * count
    for item in problem.items:
        broken += (sum(on(form.index[(item, e)]) for e in problem.engines if (item, e) in form.index) - 1) ** 2
    for left, right in problem.separate:
        broken += sum(on(form.index[(left, e)]) * on(form.index[(right, e)]) for e in problem.engines
                      if (left, e) in form.index and (right, e) in form.index)
    for engine, slack in form.slack.items():
        filled = sum(on(form.index[(item, engine)]) for item in problem.items if (item, engine) in form.index)
        filled += sum(weight * on(position) for position, weight in zip(slack, _slack_weights(problem.capacity[engine])))
        broken += (filled - problem.capacity[engine]) ** 2
    return energy + lam * broken


def exact_ground_states(problem):
    form = Formulation(problem)
    energies = [energy_by_definition(form, number) for number in range(1 << form.qubo.n)]
    return sum(1 for energy in energies if energy == min(energies))


def bound_refusal(result):
    """Verification of 8daa53f: with OR-Tools, CP-SAT's validator also refuses these models, so the
    status alone passed when the bound was removed; the reason says which rule refused."""
    return result["status"], result["plan"], result["details"].get("reason")


class ProblemTests(unittest.TestCase):
    def small(self, **changes):
        values = dict(items=("a", "b", "c"), engines=("x", "y"),
                      cost={("a", "x"): 1.0, ("a", "y"): 2.0, ("b", "x"): 1.0, ("b", "y"): 3.0, ("c", "y"): 1.0},
                      spend={("a", "x"): 0.5, ("a", "y"): 0.1, ("b", "x"): 0.5, ("b", "y"): 0.1, ("c", "y"): 0.1},
                      capacity={"x": 1}, separate=(("a", "b"),), budget=1.0, load_weight=0.0)
        values.update(changes)
        return P.AssignmentProblem(**values)

    def test_definitions_are_checked(self):
        bad = {
            "unknown pair": {"cost": {("a", "z"): 1.0}},
            "item without engine": {"cost": {("a", "x"): 1.0}},
            "nan cost": {"cost": {("a", "x"): math.nan, ("b", "x"): 1.0, ("c", "y"): 1.0}},
            "capacity range": {"capacity": {"x": 9}},
            "boolean capacity": {"capacity": {"x": True}},
            "self separation": {"separate": (("a", "a"),)},
            "duplicate separation": {"separate": (("a", "b"), ("b", "a"))},
            "budget without spend": {"spend": {}, "budget": 1.0},
            "spend on ineligible pair": {"spend": {("c", "x"): 1.0}},
            "negative load": {"load_weight": -1},
            "duplicate items": {"items": ("a", "a", "c")},
        }
        for name, change in bad.items():
            with self.subTest(name):
                with self.assertRaises(P.ProblemError):
                    self.small(**change)

    def test_the_validator_names_every_violation(self):
        problem = self.small()
        cases = {
            "unassigned": ({"a": "x", "b": "y"}, "unassigned"),
            "unauthorised": ({"a": "x", "b": "y", "c": "x"}, "not authorised"),
            "quota": ({"a": "x", "b": "x", "c": "y"}, "quota"),
            "separation": ({"a": "y", "b": "y", "c": "y"}, "share"),
            "unknown": ({"a": "x", "b": "y", "c": "y", "zz": "x"}, "unknown"),
        }
        for name, (assignment, word) in cases.items():
            with self.subTest(name):
                verdict = P.evaluate(problem, assignment)
                self.assertFalse(verdict["feasible"])
                self.assertTrue(any(word in v for v in verdict["violations"]), verdict)
        self.assertTrue(P.evaluate(problem, {"a": "x", "b": "y", "c": "y"})["feasible"])
        # Review of #87: the budget case used to sit in the table above with no expected word, so it asserted nothing.
        over = P.evaluate(self.small(budget=0.5), {"a": "x", "b": "y", "c": "y"})  # spend 0.7
        self.assertFalse(over["feasible"])
        self.assertEqual(over["violations"], [v for v in over["violations"] if "budget" in v])
        self.assertFalse(P.evaluate(problem, None)["feasible"])

    def test_json_round_trip(self):
        problem = P.random_problem(4, items=5, engines=3, budget_ratio=1.5)
        self.assertEqual(P.AssignmentProblem.from_json(problem.to_json()), problem)
        with self.assertRaises(P.ProblemError):
            P.AssignmentProblem.from_json({"items": ["a"], "engines": ["x"], "cost": [["a", "x", 1], ["a", "x", 2]]})


class QuboTests(unittest.TestCase):
    def test_slack_weights_reach_exactly_zero_to_capacity(self):
        for capacity in range(0, 20):
            weights = _slack_weights(capacity)
            sums = {sum(w for w, on in zip(weights, bits) if on) for bits in itertools.product((0, 1), repeat=len(weights))}
            self.assertEqual(sums, set(range(capacity + 1)), capacity)

    def test_authorisation_is_structural(self):
        problem = P.random_problem(11, items=6, engines=3, eligibility=0.5)
        form = Formulation(problem)
        pairs = {tuple(label[2:-1].split(",")) for label in form.qubo.labels if label.startswith("x[")}
        self.assertEqual(pairs, set(problem.cost))

    def test_energy_equals_the_objective_and_the_minimum_is_the_optimum(self):
        for seed in range(15):
            problem = P.random_problem(seed, items=4, engines=2, separations=1, quota_slack=seed % 2)
            form = Formulation(problem)
            for assignment in every_assignment(problem):
                verdict = P.evaluate(problem, assignment)
                if verdict["feasible"]:
                    self.assertAlmostEqual(form.qubo.energy(form.encode(assignment)), verdict["objective"], places=9)
            _, optimum, _ = P.exhaustive(problem)
            bits, energy = brute_minimum(form.qubo)
            self.assertAlmostEqual(energy, optimum, places=9)
            judged = form.judge(bits)
            self.assertTrue(judged["feasible"])
            self.assertAlmostEqual(judged["objective"], optimum, places=9)

    def test_every_rule_breaking_bit_vector_costs_more_than_the_optimum(self):
        problem = P.random_problem(3, items=4, engines=2, separations=1, quota_slack=0)
        form = Formulation(problem)
        _, optimum, _ = P.exhaustive(problem)
        for number in range(1 << form.qubo.n):
            bits = [(number >> k) & 1 for k in range(form.qubo.n)]
            judged = form.judge(bits)
            if not judged["feasible"]:
                self.assertGreater(form.qubo.energy(bits), optimum, judged["violations"])

    def test_the_ising_form_has_the_same_energies(self):
        problem = P.random_problem(5, items=4, engines=2)
        form = Formulation(problem)
        h, J, offset = form.qubo.ising()
        rng = random.Random(1)
        for _ in range(50):
            bits = [rng.randint(0, 1) for _ in range(form.qubo.n)]
            spins = [1 - 2 * b for b in bits]
            ising = offset + sum(v * s for v, s in zip(h, spins)) + sum(v * spins[i] * spins[j] for (i, j), v in J.items())
            self.assertAlmostEqual(form.qubo.energy(bits), ising, places=9)

    def test_an_unsafe_penalty_is_reported(self):
        problem = P.random_problem(2, items=3, engines=2)
        self.assertTrue(Formulation(problem).describe()["penaltyIsSafe"])
        self.assertFalse(Formulation(problem, penalty=0.5).describe()["penaltyIsSafe"])
        self.assertFalse(Formulation(problem).describe()["budgetEncoded"])
        with self.assertRaises(P.ProblemError):
            Formulation(problem, penalty=math.inf)


class SolverTests(unittest.TestCase):
    def test_every_answer_is_valid_and_never_beats_the_proven_optimum(self):
        for seed in range(6):
            problem = P.random_problem(seed, items=5, engines=2, separations=1, budget_ratio=1.6)
            _, optimum, _ = P.exhaustive(problem)
            for name, function in solvers.SOLVERS.items():
                with self.subTest(seed=seed, solver=name):
                    result = function(problem, seed=seed)
                    if result["assignment"] is None:
                        self.assertIn(result["status"], ("infeasible", "no-feasible-sample"))
                        continue
                    verdict = P.evaluate(problem, result["assignment"])
                    self.assertTrue(verdict["feasible"])
                    self.assertAlmostEqual(verdict["objective"], result["objective"], places=9)
                    self.assertGreaterEqual(result["objective"], optimum - 1e-9)
                    if name == "exhaustive":
                        self.assertEqual(result["status"], "optimal")

    def test_every_heuristic_solves_easy_problems(self):
        """Review of #87: a solver that never answered, or climbed instead of descending, passed every test."""
        from engineering_os.fiqr import bench
        size = bench.ASSIGNMENT_SUITES["assignment-small"]
        hits = {name: 0 for name in solvers.SOLVERS}
        for seed in range(10):
            problem = P.random_problem(seed, **size)
            _, optimum, _ = P.exhaustive(problem)
            for name, function in solvers.SOLVERS.items():
                with self.subTest(seed=seed, solver=name):
                    result = function(problem, seed=seed)
                    self.assertIn(result["status"], ("optimal", "feasible"))
                    self.assertTrue(P.evaluate(problem, result["assignment"])["feasible"])
                    hits[name] += abs(result["objective"] - optimum) <= 1e-9
        for name, count in hits.items():
            with self.subTest(solver=name):
                self.assertGreaterEqual(count, 9, "optimum reached on fewer than 9 of 10 easy instances")

    def test_local_search_records_the_same_moves_with_or_without_a_start(self):
        """Re-review of #87: the record listed `moves` as derived because one branch omitted it."""
        results = [solvers.solve_local_search(P.random_problem(seed, items=9, engines=3, separations=2,
                                                               quota_slack=0, budget_ratio=1.4), seed=seed)
                   for seed in range(10)]
        self.assertEqual({r["assignment"] is None for r in results}, {True, False})
        self.assertEqual([r["params"] for r in results], [{"moves": "reassign, swap"}] * 10)

    def test_seeds_make_runs_repeatable(self):
        problem = P.random_problem(8, items=5, engines=3)
        for name in ("simulated-annealing", "parallel-tempering", "simulated-quantum-annealing"):
            with self.subTest(name):
                self.assertEqual(solvers.SOLVERS[name](problem, seed=3), solvers.SOLVERS[name](problem, seed=3))

    def test_an_infeasible_problem_is_proved_infeasible_and_never_answered(self):
        problem = P.AssignmentProblem(items=("a", "b"), engines=("x",), cost={("a", "x"): 1.0, ("b", "x"): 1.0},
                                      capacity={"x": 1})
        self.assertEqual(solvers.solve_exhaustive(problem)["status"], "infeasible")
        for name, function in solvers.SOLVERS.items():
            with self.subTest(name):
                self.assertIsNone(function(problem, seed=1)["assignment"])

    def test_the_trotter_coupling_reproduces_one_free_spin_exactly(self):
        """Review of #87: the slices were P times too stiff. One spin with no classical field must give
        Tr exp((gamma/T) sigma_x) = 2 cosh(gamma/T) for any number of slices P."""
        # The last case has gamma / (P T) = 5e-10, below the 1e-8 where the coupling is taken from logs.
        for gamma, temperature, slices in ((0.7, 0.5, 8), (3.0, 0.02, 16), (0.05, 0.3, 4), (1e-3, 0.02, 16),
                                           (1.6e-10, 0.02, 16)):
            with self.subTest(gamma=gamma, temperature=temperature, slices=slices):
                a = gamma / (slices * temperature)
                k = solvers.trotter_coupling(gamma, temperature, slices) / temperature
                weight = 0.5 * math.sinh(2 * a)
                chain = weight ** (slices / 2) * ((2 * math.cosh(k)) ** slices + (2 * math.sinh(k)) ** slices)
                self.assertAlmostEqual(chain / (2 * math.cosh(gamma / temperature)), 1.0, places=9)

    def test_a_solver_verdict_is_never_trusted(self):
        problem = P.AssignmentProblem(items=("a",), engines=("x", "y"), cost={("a", "x"): 1.0})
        result = solvers._result("rogue", "classical-heuristic", problem, [{"a": "y"}], 0, {})
        self.assertEqual((result["status"], result["assignment"]), ("no-feasible-sample", None))


class QaoaTests(unittest.TestCase):
    def test_the_state_is_normalised_and_starts_uniform(self):
        problem = P.random_problem(1, items=3, engines=2)
        form = Formulation(problem)
        n = form.qubo.n
        energies = [form.qubo.energy([(k >> q) & 1 for q in range(n)]) for k in range(1 << n)]
        sim = qaoa._Simulator(energies, form.qubo.scale())
        self.assertTrue(all(abs(p - 1 / (1 << n)) < 1e-12 for p in sim.state([0.0], [0.0])))
        self.assertAlmostEqual(sum(sim.state([0.7, 0.2], [0.3, 0.9])), 1.0, places=12)
        cvar = sim.expectation(sim.state([0.7], [0.3]), 0.25)
        self.assertLessEqual(cvar, sim.expectation(sim.state([0.7], [0.3]), None) + 1e-12)

    def test_one_qubit_follows_the_closed_form(self):
        """Review of #87: without Qiskit nothing checked the dynamics. For one qubit with energies (0, c),
        the cost phase exp(-i gamma C) and the mixer exp(-i beta X) give P(1) = (1 + sin 2beta sin gamma c) / 2.
        The simulator's sign conventions are the ones `test_the_simulator_agrees_with_qiskit` checks."""
        for c, gamma, beta in ((1.0, 0.7, 0.3), (-2.5, 1.1, 0.9), (0.4, -0.6, 2.0)):
            with self.subTest(c=c, gamma=gamma, beta=beta):
                p0, p1 = qaoa._Simulator([0.0, c], 1.0).state([gamma], [beta])
                self.assertAlmostEqual(p1, (1 + math.sin(2 * beta) * math.sin(gamma * c)) / 2, places=12)
                self.assertAlmostEqual(p0 + p1, 1.0, places=12)

    def test_separate_qubits_evolve_independently(self):
        """With energy sum(c_q x_q) the state stays a product, so P(x) is the product of one-qubit closed forms.
        This checks each qubit's bit position in the simulator."""
        weights, gammas, betas = (0.7, -1.3, 2.1), (0.4, 0.9), (0.8, 0.25)
        energies = [sum(c for q, c in enumerate(weights) if k >> q & 1) for k in range(8)]
        probabilities = qaoa._Simulator(energies, 1.0).state(list(gammas), list(betas))
        for k, probability in enumerate(probabilities):
            expected = 1.0
            for q, c in enumerate(weights):
                one = qaoa._Simulator([0.0, c], 1.0).state(list(gammas), list(betas))[1]
                expected *= one if k >> q & 1 else 1 - one
            self.assertAlmostEqual(probability, expected, places=12)

    def test_optimised_angles_beat_uniform_sampling(self):
        # Every assignment of the tied instance is optimal: four ground states, so a count of one is wrong.
        tied = P.AssignmentProblem.from_json({"items": ["a", "b"], "engines": ["x", "y"],
                                              "cost": [["a", "x", 1], ["a", "y", 1], ["b", "x", 1], ["b", "y", 1]]})
        cases = [(seed, P.random_problem(seed, items=3, engines=2, separations=1)) for seed in range(5)]
        for seed, problem in cases + [(0, tied)]:
            with self.subTest(seed=seed, items=len(problem.items)):
                details = qaoa.solve_qaoa(problem, seed=seed, depth=1, shots=256, restarts=1, max_evals=60)["details"]
                # Review of #87: the bar is uniform sampling's chance of a ground state, which
                # depends on how many there are, not a fixed two.
                # Verification of 8daa53f: the count is the exact one, not one within a tolerance.
                self.assertEqual(details["groundStates"], exact_ground_states(problem))
                if problem is tied:
                    # Re-review of 4b03bfb: without this, a change that broke the tie would quietly
                    # remove the case the "count of one is wrong" guard depends on.
                    self.assertEqual(details["groundStates"], 4)
                uniform = details["groundStates"] / 2 ** details["circuit"]["qubits"]
                self.assertGreater(details["groundStateProbability"], uniform)

    def test_qaoa_answers_are_judged_and_reported(self):
        problem = P.random_problem(7, items=3, engines=2, separations=1)
        _, optimum, _ = P.exhaustive(problem)
        result = qaoa.solve_qaoa(problem, seed=2, depth=1, shots=512, restarts=1, max_evals=60)
        self.assertEqual(result["family"], "quantum-simulation")
        self.assertGreaterEqual(result["objective"], optimum - 1e-9)
        details = result["details"]
        self.assertTrue(0 <= details["groundStateProbability"] <= 1)
        self.assertEqual(result["samples"], 512)
        self.assertIn("no speedup", details["note"])
        circuit = details["circuit"]
        self.assertEqual(circuit["cx"], 2 * circuit["zzTerms"])
        self.assertEqual(result, qaoa.solve_qaoa(problem, seed=2, depth=1, shots=512, restarts=1, max_evals=60))

    def test_too_many_qubits_are_refused_not_attempted(self):
        problem = P.random_problem(1, items=9, engines=3)
        result = qaoa.solve_qaoa(problem, seed=1)
        self.assertEqual((result["status"], result["assignment"]), ("refused", None))
        with self.assertRaises(ValueError):
            qaoa.solve_qaoa(P.random_problem(1, items=2, engines=2), cvar=1.5)

    def test_nelder_mead_finds_a_quadratic_minimum(self):
        point, value, _ = qaoa.nelder_mead(lambda p: (p[0] - 1) ** 2 + (p[1] + 2) ** 2, [0.0, 0.0], max_evals=400)
        self.assertLess(value, 1e-6)
        self.assertAlmostEqual(point[0], 1, places=2)

    @unittest.skipUnless(importlib.util.find_spec("qiskit"), "Qiskit is optional")
    def test_the_simulator_agrees_with_qiskit(self):
        from engineering_os.fiqr import bench
        self.assertTrue(bench.qiskit_cross_check()["agrees"])


class ScheduleTests(unittest.TestCase):
    def jobs(self):
        return [schedule.Job("a", 3, (("x", 1.0), ("y", 2.0)), paths=("src/a",)),
                schedule.Job("b", 2, (("x", 1.0),), deps=("a",), paths=("src/b",)),
                schedule.Job("c", 4, (("y", 1.0),), paths=("src/a/deep.py",), deadline=3)]

    def test_the_validator_names_every_violation(self):
        problem = schedule.ScheduleProblem(self.jobs(), {"x": 1, "y": 1}, budget=10.0)
        good = {"a": {"engine": "x", "start": 0}, "b": {"engine": "x", "start": 3}, "c": {"engine": "y", "start": 3}}
        verdict = schedule.check(problem, good)
        self.assertTrue(verdict["feasible"], verdict)
        self.assertEqual((verdict["makespan"], verdict["tardiness"]), (7, 4))
        cases = {
            "precedence": ({**good, "b": {"engine": "x", "start": 2}}, "before"),
            "path overlap": ({**good, "c": {"engine": "y", "start": 2}}, "share files"),
            "unauthorised": ({**good, "c": {"engine": "x", "start": 7}}, "not authorised"),
            "negative": ({**good, "a": {"engine": "x", "start": -1}}, "non-negative"),
            "missing": ({"a": good["a"], "b": good["b"]}, "unscheduled"),
        }
        for name, (plan, word) in cases.items():
            with self.subTest(name):
                verdict = schedule.check(problem, plan)
                self.assertFalse(verdict["feasible"])
                self.assertTrue(any(word in v for v in verdict["violations"]), verdict["violations"])
        crowded = schedule.ScheduleProblem([schedule.Job("p", 2, (("x", 0.0),)), schedule.Job("q", 2, (("x", 0.0),))], {"x": 1})
        self.assertIn("at once", " ".join(schedule.check(crowded, {"p": {"engine": "x", "start": 0},
                                                                    "q": {"engine": "x", "start": 1}})["violations"]))
        poor = schedule.ScheduleProblem(self.jobs(), {"x": 1, "y": 1}, budget=2.5)
        self.assertIn("budget", " ".join(schedule.check(poor, good)["violations"]))

    def test_definitions_are_checked(self):
        with self.assertRaises(schedule.ScheduleError):
            schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 1.0),), deps=("b",)),
                                      schedule.Job("b", 1, (("x", 1.0),), deps=("a",))], {"x": 1})
        for job in (schedule.Job("a", 0, (("x", 1.0),)), schedule.Job("a", 1, ()),
                    schedule.Job("a", 1, (("z", 1.0),)), schedule.Job("a", 1, (("x", math.nan),))):
            with self.subTest(job=job), self.assertRaises(schedule.ScheduleError):
                schedule.ScheduleProblem([job], {"x": 1})

    def test_money_is_counted_in_exact_micro_units(self):
        """Review of #87: CP-SAT rounded each cost and floored the budget while `check` summed floats,
        so a proof of infeasibility could be false. Money is now whole micro-units for every solver."""
        jobs = [schedule.Job("a", 1, (("x", 0.1),)), schedule.Job("b", 1, (("x", 0.2),))]
        plan = {"a": {"engine": "x", "start": 0}, "b": {"engine": "x", "start": 1}}
        self.assertTrue(schedule.check(schedule.ScheduleProblem(jobs, {"x": 1}, budget=0.3), plan)["feasible"])
        tight = schedule.check(schedule.ScheduleProblem(jobs, {"x": 1}, budget=0.299999), plan)
        self.assertFalse(tight["feasible"])
        self.assertEqual(tight["cost"], 0.3)
        # Review of #87: 1e-10 was rounded to 0, and a large six-decimal value was refused.
        large = schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 16777216.000001),))], {"x": 1},
                                         budget=999999999.999999, cost_weight=0.000001)
        self.assertEqual((large.cost_units("a", "x"), large.budget_units), (16777216000001, 999999999999999))

        # Re-review of #87: a float subclass's own repr, or a caller's low decimal precision, must not
        # change the units or turn a value into the wrong exception.
        class Money(float):
            def __repr__(self):
                return f"Money({float.__repr__(self)})"

        with decimal.localcontext() as context:
            context.prec = 5
            odd = schedule.ScheduleProblem([schedule.Job("a", 1, (("x", Money(16777216.000001)),))], {"x": 1},
                                           cost_weight=Money(0.5))
        self.assertEqual((odd.cost_units("a", "x"), odd.weight_units[1]), (16777216000001, 500000))
        with self.assertRaises(schedule.ScheduleError):
            schedule.ScheduleProblem([schedule.Job("a", 1, (("x", Money(1e-10)),))], {"x": 1})
        for bad in ({"cost": 1.0000006}, {"budget": 3.0000018}, {"budget": 1e10}, {"cost_weight": 1e-7},
                    {"tardiness_weight": -1.0}, {"cost": True}, {"cost": 1e-10}, {"cost_weight": 1e-10},
                    {"tardiness_weight": 1.0000000001}, {"budget": 1e-10}):
            with self.subTest(bad=bad), self.assertRaises(schedule.ScheduleError):
                schedule.ScheduleProblem([schedule.Job("a", 1, (("x", bad.get("cost", 1.0)),))], {"x": 1},
                                         **{k: v for k, v in bad.items() if k != "cost"})

    def test_check_computes_the_objective_from_the_integers_cp_sat_optimises(self):
        """Review of #87: `check` multiplied float weights while CP-SAT optimised integers, so the two
        could rank plans differently. The objective is now one division of exact integers."""
        rng = random.Random(5)
        for seed in range(20):
            jobs = [schedule.Job(f"j{i}", rng.randint(1, 4), (("x", rng.randint(0, 999999) / 1e6),),
                                 deadline=rng.randint(1, 6)) for i in range(5)]
            tardiness_weight, cost_weight = rng.randint(1, 10 ** 7) / 1e6, rng.randint(1, 10 ** 7) / 1e6
            problem = schedule.ScheduleProblem(jobs, {"x": 5}, tardiness_weight=tardiness_weight,
                                               cost_weight=cost_weight)
            plan = {f"j{i}": {"engine": "x", "start": rng.randint(0, 3)} for i in range(5)}
            verdict = schedule.check(problem, plan)
            exact = (verdict["makespan"] + Fraction(repr(tardiness_weight)) * verdict["tardiness"]
                     + Fraction(repr(cost_weight)) * sum(Fraction(repr(job.engines[0][1])) for job in jobs))
            with self.subTest(seed=seed):
                self.assertEqual(verdict["objective"], float(exact))

    def test_cp_sat_refuses_an_objective_it_cannot_hold_exactly(self):
        # 10**15 - 1 micro-units shares no factor with 10, so the coefficients' common factor is 1.
        problem = schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 999999999.999999),))], {"x": 1},
                                           cost_weight=999999999.999999)
        result = schedule.solve_cpsat(problem)
        self.assertEqual(bound_refusal(result), ("refused", None, BOUND_REASON))

    def test_cp_sat_counts_every_engine_a_job_may_use_in_its_bound(self):
        """Re-review of #87: the bound counted one engine per job, but CP-SAT bounds the expression
        with every presence flag set, so this model overflowed int64 instead of being refused."""
        engines = [f"e{k}" for k in range(40)]
        jobs = [schedule.Job(f"j{i}", 1, tuple((e, 999999999.999999) for e in engines)) for i in range(256)]
        problem = schedule.ScheduleProblem(jobs, {e: 1 for e in engines}, tardiness_weight=0, cost_weight=0.000001)
        result = schedule.solve_cpsat(problem)
        self.assertEqual(bound_refusal(result), ("refused", None, BOUND_REASON))

    def test_cp_sat_bounds_the_reduced_objective_so_a_long_horizon_is_accepted(self):
        """Review of #87: the 2**62 bound was taken before dividing by the coefficients' common factor,
        so default weights refused any horizon past about 4.6 million."""
        problem = schedule.ScheduleProblem([schedule.Job("a", 10 ** 7, (("x", 1.0),))], {"x": 1})
        result = schedule.solve_cpsat(problem)
        self.assertIn(result["status"], ("optimal", "unavailable"))
        if result["status"] == "optimal":
            self.assertEqual(result["objective"], 10 ** 7)

    def test_cp_sat_limit_is_two_to_the_62_minus_one(self):
        """Re-review of 4b03bfb: a budget sum of exactly 2**62 passed the bound, and CP-SAT then
        returned MODEL_INVALID (exit 1, "no answer") instead of the problem being refused."""
        self.assertEqual(schedule.CP_SAT_LIMIT, 2 ** 62 - 1)

        def problem(last):
            engines = tuple((f"e{i}", 1e9) for i in range(4611)) + (("e4611", last),)
            return schedule.ScheduleProblem([schedule.Job("a", 1, engines)], {e: 1 for e, _ in engines}, budget=1e9)
        past, at_limit = problem(686018427.387904), problem(686018427.387903)
        self.assertEqual(sum(past.cost_units("a", e) for e, _ in past.jobs["a"].engines), 2 ** 62)
        self.assertEqual(bound_refusal(schedule.solve_cpsat(past)), ("refused", None, BOUND_REASON))
        self.assertEqual(schedule.solve_cpsat(at_limit)["status"], "optimal" if HAS_ORTOOLS else "unavailable")

    def test_cp_sat_bounds_the_budget_sum_even_without_a_cost_weight(self):
        """Re-review of 4b03bfb: removing the budget-sum clause failed no test. Only that clause
        refuses this problem: the objective holds no cost, but the budget sum is 5.12e18."""
        engines = [f"e{k}" for k in range(20)]
        jobs = [schedule.Job(f"j{i}", 1, tuple((e, 1e9) for e in engines)) for i in range(256)]
        problem = schedule.ScheduleProblem(jobs, {e: 256 for e in engines}, budget=1.0, cost_weight=0.0)
        self.assertEqual(bound_refusal(schedule.solve_cpsat(problem)), ("refused", None, BOUND_REASON))

    def test_cp_sat_bounds_the_horizon_and_clamps_a_late_deadline(self):
        """Re-review of 4b03bfb: a duration of 2**61 passed the bound and CP-SAT returned MODEL_INVALID,
        and a deadline of 2**63 raised TypeError. A deadline past the horizon never binds.

        CP-SAT checks each side of a sum, so an interval's start + size is the largest: 2H. A probe with
        OR-Tools 9.15.6755 solved H = (2**62 - 1) // 2 and returned MODEL_INVALID for one more."""
        edge = schedule.CP_SAT_LIMIT // 2
        past = schedule.ScheduleProblem([schedule.Job("a", edge + 1, (("x", 1.0),))], {"x": 1})
        self.assertEqual(bound_refusal(schedule.solve_cpsat(past)), ("refused", None, BOUND_REASON))
        for deadline in (0, 2 ** 63):
            with self.subTest(deadline=deadline):
                problem = schedule.ScheduleProblem([schedule.Job("a", edge, (("x", 1.0),), deadline=deadline)], {"x": 1})
                result = schedule.solve_cpsat(problem)
                self.assertEqual(result["status"], "optimal" if HAS_ORTOOLS else "unavailable")
                if HAS_ORTOOLS:
                    late = edge if deadline == 0 else 0
                    self.assertEqual((result["makespan"], result["objective"]), (edge, float(edge + late)))

    def test_cp_sat_caps_a_capacity_past_its_limit(self):
        """Second review of the 4b03bfb fixes: capacity reached CP-SAT unchanged; 2**62 was MODEL_INVALID
        and 2**63 raised RuntimeError. With demands of 1, a capacity past the job count never binds."""
        for slots in (2 ** 62, 2 ** 63, 2 ** 64):
            with self.subTest(slots=slots):
                problem = schedule.ScheduleProblem([schedule.Job("a", 2, (("x", 1.0),)), schedule.Job("b", 3, (("x", 1.0),))],
                                                   {"x": slots})
                result = schedule.solve_cpsat(problem)
                self.assertEqual(result["status"], "optimal" if HAS_ORTOOLS else "unavailable")
                if HAS_ORTOOLS:
                    self.assertEqual(result["makespan"], 3)

    def test_cp_sat_takes_a_dependency_that_sorts_after_its_job(self):
        """Codex review of 61e8236: CP-SAT added each precedence while it created the variables in id
        order, so job a depending on job z raised KeyError('z') where OR-Tools is installed."""
        jobs = [schedule.Job("a", 2, (("x", 1.0),), ("z",)), schedule.Job("z", 3, (("x", 1.0),)),
                schedule.Job("m", 1, (("x", 1.0),), ("a", "z"))]
        problem = schedule.ScheduleProblem(jobs, {"x": 2})
        result = schedule.solve_cpsat(problem)
        self.assertEqual(result["status"], "optimal" if HAS_ORTOOLS else "unavailable")
        if HAS_ORTOOLS:
            starts = {job: row["start"] for job, row in result["plan"].items()}
            self.assertEqual((starts["z"], starts["a"], starts["m"], result["makespan"]), (0, 3, 5, 6))

    def test_cp_sat_bounds_the_cost_sum_only_with_a_budget(self):
        """Second review of the 4b03bfb fixes: with no budget the costs form no CP-SAT sum, so a cost sum
        past the limit is not a reason to refuse (a probe with OR-Tools 9.15.6755 solved this problem)."""
        engines = tuple((f"e{i}", 1e9) for i in range(4612))
        problem = schedule.ScheduleProblem([schedule.Job("a", 1, engines)], {e: 1 for e, _ in engines})
        self.assertGreater(sum(problem.cost_units("a", e) for e, _ in engines), schedule.CP_SAT_LIMIT)
        self.assertEqual(schedule.solve_cpsat(problem)["status"], "optimal" if HAS_ORTOOLS else "unavailable")

    def test_a_huge_int_cost_is_refused_by_the_one_money_rule(self):
        """Re-review of 4b03bfb: a cost of 10**400 raised OverflowError instead of ScheduleError,
        and the money rule had two copies."""
        with self.assertRaisesRegex(schedule.ScheduleError, "from 0 to"):
            schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 10 ** 400),))], {"x": 1})
        self.assertIs(schedule.exact_money, contract.exact_money)

    def test_heuristic_plans_are_valid_and_never_beat_the_lower_bound(self):
        for seed in range(5):
            problem = schedule.random_schedule(seed, jobs=14, budget_ratio=1.5 if seed % 2 else None)
            for name in ("critical-path-sgs", "sgs-annealing"):
                with self.subTest(seed=seed, solver=name):
                    result = schedule.SOLVERS[name](problem, seed=seed)
                    # Review of #87: an invalid plan becomes plan None, so skipping None hid every broken rule.
                    self.assertNotEqual(result["status"], "infeasible-answer", result["violations"])
                    if problem.budget is None:
                        self.assertEqual(result["status"], "feasible")
                    if result["plan"] is None:
                        continue
                    self.assertTrue(schedule.check(problem, result["plan"])["feasible"])
                    self.assertGreaterEqual(result["makespan"], problem.lower_bound())

    def test_annealing_starts_from_the_critical_path_plan_and_improves_on_it(self):
        worse = 0
        for seed in range(5):
            problem = schedule.random_schedule(seed, jobs=14)
            greedy = schedule.solve_greedy(problem, seed=seed)["objective"]
            annealed = schedule.solve_annealing(problem, seed=seed)["objective"]
            with self.subTest(seed=seed):
                self.assertLessEqual(annealed, greedy + 1e-9)
            worse += annealed < greedy - 1e-9
        self.assertGreaterEqual(worse, 3, "annealing improved on the critical-path plan in fewer than 3 of 5")

    def test_without_ortools_cp_sat_is_unavailable_not_skipped(self):
        problem = schedule.random_schedule(1, jobs=4)
        with mock.patch.dict("sys.modules", {"ortools": None, "ortools.sat": None, "ortools.sat.python": None}):
            result = schedule.solve_cpsat(problem)
        self.assertEqual((result["status"], result["plan"]), ("unavailable", None))

    @unittest.skipUnless(HAS_ORTOOLS, "OR-Tools is optional")
    def test_a_cp_sat_optimum_counts_every_micro_unit(self):
        """Only cost terms of 1e-12 separate the engines here; rounding them away made every plan look optimal."""
        jobs = [schedule.Job(f"j{i}", 2, (("x", 0.000002), ("y", 0.000001))) for i in range(6)]
        problem = schedule.ScheduleProblem(jobs, {"x": 6, "y": 6}, cost_weight=0.000001)
        result = schedule.solve_cpsat(problem, seed=1)
        self.assertEqual(result["status"], "optimal")
        self.assertEqual({row["engine"] for row in result["plan"].values()}, {"y"})

    @unittest.skipUnless(HAS_ORTOOLS, "OR-Tools is optional")
    def test_cp_sat_optimum_is_never_beaten_by_a_heuristic(self):
        for seed in range(4):
            problem = schedule.random_schedule(seed, jobs=10, budget_ratio=1.4)
            exact = schedule.solve_cpsat(problem, seed=1)
            # Review of #87: a model that drops a rule still reports OPTIMAL; its plan then fails `check`.
            self.assertEqual((exact["details"]["solverStatus"], exact["status"]), ("OPTIMAL", "optimal"), exact["violations"])
            self.assertTrue(schedule.check(problem, exact["plan"])["feasible"])
            for name in ("critical-path-sgs", "sgs-annealing"):
                heuristic = schedule.SOLVERS[name](problem, seed=1)
                if heuristic["objective"] is not None:
                    self.assertGreaterEqual(heuristic["objective"], exact["objective"] - 1e-9)


class PortfolioTests(unittest.TestCase):
    def candidate(self, **changes):
        values = dict(name="greedy", family="classical-heuristic", available=True, trials=20, feasible=20,
                      mean_gap=0.05, p95_ms=1.0, cost_usd=0.0, evidence="c" * 64)
        values.update(changes)
        return portfolio.SolverCandidate(**values)

    def test_only_solvers_this_host_can_run_are_available(self):
        """Review of #87: `select` trusted the recording host's packages and picked CP-SAT where OR-Tools is absent."""
        stats = {"status": "measured", "family": "classical-exact", "runs": 10, "feasible": 10, "gap": None,
                 "wallMs": {"p50": 1.0, "p95": 2.0}, "costUsd": 0.0, "refusedRuns": 0}
        record = {"schema": portfolio.RECORD_SCHEMA,
                  "suites": [{"suite": "s", "solvers": {"cp-sat": stats, "critical-path-sgs": dict(stats)}}]}
        with mock.patch.dict(portfolio.NEEDS, {"cp-sat": "fiqr_no_such_module"}):
            found = {c.name: c.available for c in portfolio.candidates_from_evidence(record, "c" * 64, "s")}
            self.assertEqual(found, {"cp-sat": False, "critical-path-sgs": True})
            chosen = portfolio.select_solver(portfolio.candidates_from_evidence(record, "c" * 64, "s"), max_ms=10.0,
                                             min_feasibility=0.5)
            self.assertEqual(chosen["selected"], "critical-path-sgs")
            self.assertEqual(chosen["rejected"], {"cp-sat": "not available on this host"})
        named = portfolio.candidates_from_evidence(record, "c" * 64, "s", available={"critical-path-sgs"})
        self.assertEqual({c.name: c.available for c in named}, {"cp-sat": False, "critical-path-sgs": True})
        self.assertEqual(portfolio.runs_here("cp-sat"), HAS_ORTOOLS)
        self.assertTrue(portfolio.runs_here("greedy"))

    def test_wilson_bounds(self):
        self.assertAlmostEqual(portfolio.wilson_lower(9, 10), 0.5958, places=3)
        self.assertEqual(portfolio.wilson_lower(0, 0), 0.0)
        self.assertGreater(portfolio.wilson_lower(100, 100), 0.96)

    def test_records_are_checked(self):
        for change in ({"p95_ms": math.nan}, {"feasible": 21}, {"evidence": "abc"}, {"available": 1},
                       {"family": "quantum-magic"}, {"mean_gap": -0.1}, {"name": "Bad Name"}, {"trials": 2.0}):
            with self.subTest(change), self.assertRaises(portfolio.PortfolioError):
                self.candidate(**change)

    def test_selection_order_and_every_rejection(self):
        candidates = [
            self.candidate(name="exact", family="classical-exact", mean_gap=0.0, p95_ms=50.0),
            self.candidate(name="fast", mean_gap=0.0, p95_ms=2.0),
            self.candidate(name="unknown-gap", mean_gap=None, p95_ms=0.1),
            self.candidate(name="hardware", family="quantum-hardware", mean_gap=0.0),
            self.candidate(name="few", trials=3, feasible=3),
            self.candidate(name="flaky", feasible=14),
            self.candidate(name="slow", p95_ms=500.0),
            self.candidate(name="paid", cost_usd=1.0),
            self.candidate(name="absent", available=False),
        ]
        # 20 of 20 feasible has a Wilson lower bound near 0.84, so the default 0.9 admits nobody.
        self.assertIsNone(portfolio.select_solver(candidates, max_ms=100.0)["selected"])
        result = portfolio.select_solver(candidates, max_ms=100.0, min_feasibility=0.8)
        self.assertEqual(result["selected"], "fast")
        self.assertEqual([row["name"] for row in result["ranking"]], ["fast", "exact", "unknown-gap"])
        self.assertEqual(set(result["rejected"]), {"hardware", "few", "flaky", "slow", "paid", "absent"})
        self.assertEqual(result["policy"], portfolio.POLICY)
        allowed = portfolio.select_solver(candidates, max_ms=100.0, min_feasibility=0.8, allow_hardware=True)
        self.assertEqual([row["name"] for row in allowed["ranking"]], ["hardware", "fast", "exact", "unknown-gap"])  # 1 ms beats 2 ms at equal gap
        self.assertIsNone(portfolio.select_solver([], max_ms=1.0)["selected"])
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.select_solver([self.candidate(), self.candidate()], max_ms=1.0)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.select_solver(candidates, max_ms=math.inf)



def printed(value):
    """A number as the decimal it prints as: the reading `problem` documents, written independently."""
    return Fraction(repr(float(value)))


def exact_optimum(problem):
    """Enumeration with fractions: the reference for the integer arithmetic of `problem`."""
    best = None
    for assignment in every_assignment(problem):
        counts = {engine: 0 for engine in problem.engines}
        for item in problem.items:
            counts[assignment[item]] += 1
        if any(counts[engine] > limit for engine, limit in problem.capacity.items()):
            continue
        if any(assignment[left] == assignment[right] for left, right in problem.separate):
            continue
        spend = sum(printed(problem.spend.get((item, assignment[item]), 0.0)) for item in problem.items)
        if problem.budget is not None and spend > printed(problem.budget):
            continue
        value = sum(printed(problem.cost[(item, assignment[item])]) for item in problem.items) \
            + printed(problem.load_weight) * sum(count * count for count in counts.values())
        if best is None or value < best[1]:
            best = (assignment, value, spend)
    return best


class FinalReviewSolverTests(unittest.TestCase):
    """Final review of a50df05."""

    def test_the_optimum_and_the_budget_are_decided_exactly(self):
        """math:F1: absolute tolerances made exhaustive return a worse answer labelled optimal."""
        def one(**fields):
            return P.AssignmentProblem.from_json({"items": ["a"], "engines": ["x", "y"], **fields})
        cases = {
            "tiny costs": one(cost=[["a", "x", 2e-13], ["a", "y", 1e-13]]),
            "budget of zero": one(cost=[["a", "x", 1], ["a", "y", 2]], spend=[["a", "x", 5e-10], ["a", "y", 0]], budget=0),
            "near-equal costs": one(cost=[["a", "x", 1.0000000000002], ["a", "y", 1.0000000000001]]),
        }
        for name, problem in cases.items():
            with self.subTest(name):
                self.assertEqual(P.exhaustive(problem)[0], {"a": "y"})
                result = solvers.solve_exhaustive(problem)
                self.assertEqual((result["status"], result["assignment"]), ("optimal", {"a": "y"}))
        over = P.evaluate(cases["budget of zero"], {"a": "x"})
        self.assertEqual((over["feasible"], over["rules"], over["spend"]), (False, ["budget"], 5e-10))

    def test_exhaustive_keeps_the_first_of_equal_optima(self):
        """Documented in `exhaustive`: a `<=` there returned the last of four tied optima and every test passed."""
        tied = P.AssignmentProblem.from_json({"items": ["a", "b"], "engines": ["x", "y"],
                                              "cost": [["a", "x", 1], ["a", "y", 1], ["b", "x", 1], ["b", "y", 1]]})
        values = {P.evaluate(tied, {"a": a, "b": b})["objective"] for a in "xy" for b in "xy"}
        self.assertEqual(len(values), 1)
        self.assertEqual(P.exhaustive(tied), ({"a": "x", "b": "x"}, values.pop(), 4))
        self.assertEqual(solvers.solve_exhaustive(tied)["assignment"], {"a": "x", "b": "x"})

    def test_exhaustive_matches_fractions_at_every_scale(self):
        """The integer arithmetic agrees with exact fractions, and reports each figure rounded once."""
        rng = random.Random(20261205)
        for index in range(60):
            scale = rng.choice([1e-13, 1e-7, 1.0, 1e6, 1e12])
            items, engines = [f"i{k}" for k in range(rng.randint(1, 4))], ["x", "y", "z"][:rng.randint(1, 3)]
            cost = {(i, e): rng.uniform(-1, 10) * scale for i in items for e in engines if rng.random() < 0.8}
            for item in items:
                cost.setdefault((item, engines[0]), rng.uniform(0, 10) * scale)
            spend = {pair: rng.uniform(0, 1) * rng.choice([1e-10, 1.0, 1e9]) for pair in cost}
            budget = rng.choice([None, sum(spend.values()) * rng.uniform(0.2, 0.9)])
            problem = P.AssignmentProblem(items=tuple(items), engines=tuple(engines), cost=cost,
                                          spend=spend if budget is not None or rng.random() < 0.5 else {},
                                          budget=budget, load_weight=rng.choice([0.0, 0.1 * scale, 0.3]),
                                          separate=((items[0], items[1]),) if len(items) > 1 and rng.random() < 0.5 else ())
            with self.subTest(index=index):
                best, value, _ = P.exhaustive(problem)
                reference = exact_optimum(problem)
                if reference is None:
                    self.assertIsNone(best)
                    continue
                self.assertEqual((best, value), (reference[0], float(reference[1])))
                verdict = P.evaluate(problem, best)
                self.assertEqual((verdict["objective"], verdict["spend"]), (float(reference[1]), float(reference[2])))
                self.assertEqual(solvers.solve_exhaustive(problem)["objective"], float(reference[1]))

    def test_huge_or_malformed_numbers_and_names_are_refused(self):
        """math:F5, math:F6: OverflowError and TypeError escaped the command line with exit 1."""
        base = {"items": ["a", "b"], "engines": ["x"], "cost": [["a", "x", 1], ["b", "x", 1]]}
        cases = {
            "a huge int": dict(base, cost=[["a", "x", 10 ** 400], ["b", "x", 1]]),
            "a spend sum past a float": dict(base, spend=[["a", "x", 1e308], ["b", "x", 1e308]]),
            "a cost past the bound": dict(base, cost=[["a", "x", 1e16], ["b", "x", 1]]),
            "a list for a name": dict(base, cost=[[["a"], "x", 1], ["b", "x", 1]]),
            "a dict for a name": dict(base, cost=[["a", {"k": 1}, 1], ["b", "x", 1]]),
            "a list in a spend row": dict(base, spend=[[["a"], "x", 1]]),
            "a list in a pair": dict(base, separate=[[["a"], "b"]]),
            "a one-name pair": dict(base, separate=[["a"]]),
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(P.ProblemError):
                P.AssignmentProblem.from_json(data)
        with self.assertRaises(P.ProblemError):
            P.AssignmentProblem(items=("a", "b"), engines=("x",), cost={("a", "x"): 1.0, ("b", "x"): 1.0},
                                separate=((["a"], "b"),))
        self.assertEqual(P.AssignmentProblem.from_json(dict(base, cost=[["a", "x", 1e15], ["b", "x", -1e15]])).cost[("a", "x")], 1e15)

    def test_rule_kinds_come_from_the_validator(self):
        """math:F4 and TS-11: kinds were read from words in the text, which carries item and engine names."""
        base = dict(capacity={}, separate=(), budget=None)
        cases = {
            "unassigned": (base, {"a": "x", "b": "y"}, {"unassigned"}),
            "unauthorised": (base, {"a": "x", "b": "y", "c": "x"}, {"unauthorised"}),
            "quota": (dict(base, capacity={"x": 1}), {"a": "x", "b": "x", "c": "y"}, {"quota"}),
            "separation": (dict(base, separate=(("a", "b"),)), {"a": "y", "b": "y", "c": "y"}, {"separation"}),
            "budget": (dict(base, budget=1.0), {"a": "x", "b": "x", "c": "y"}, {"budget"}),
            "other": (base, {"a": "x", "b": "y", "c": "y", "z": "x"}, {"other"}),
        }
        for name, (changes, assignment, kinds) in cases.items():
            with self.subTest(name):
                problem = ProblemTests.small(self, **changes)
                self.assertEqual(set(P.evaluate(problem, assignment)["rules"]), kinds)
                self.assertEqual(solvers._result("t", "f", problem, [assignment], 0, {})["rejected"],
                                 {kind: 1 for kind in kinds})
        names = ("budget-review", "quota-unassigned")
        tricky = P.AssignmentProblem(items=names, engines=("budget-x", "quota-free"),
                                     cost={(i, e): 1.0 for i in names for e in ("budget-x", "quota-free")},
                                     separate=(names,))
        for engine in tricky.engines:
            with self.subTest(engine=engine):
                self.assertEqual(solvers._result("t", "f", tricky, [{name: engine for name in names}], 0, {})["rejected"],
                                 {"separation": 1})

    def test_qaoa_counts_shots_not_bit_strings(self):
        """math:F3: `rejected` counted distinct strings while `samples` counted shots."""
        result = qaoa.solve_qaoa(P.random_problem(7, items=3, engines=2, separations=1), seed=0)
        infeasible = result["samples"] - result["feasibleSamples"]
        self.assertEqual(result["samples"], 1024)
        self.assertGreater(infeasible, result["details"]["distinctBitstrings"])
        self.assertGreaterEqual(sum(result["rejected"].values()), infeasible)  # every infeasible shot broke a rule
        self.assertTrue(all(count <= infeasible for count in result["rejected"].values()), result["rejected"])
        with self.assertRaises(ValueError):
            solvers._result("t", "f", P.random_problem(1), [None, None], 0, {}, weights=[1])
        with self.assertRaises(ValueError):
            solvers._result("t", "f", P.random_problem(1), [None], 0, {}, weights=[0])

    def test_simulated_quantum_annealing_needs_two_slices(self):
        """math:F2: with one slice, the slice was its own neighbour, which coupled every spin to itself."""
        for slices in (1, 0, 2.0):
            with self.subTest(slices=slices), self.assertRaisesRegex(P.ProblemError, "at least 2"):
                solvers.solve_sqa(P.random_problem(0), slices=slices)
        self.assertIn(solvers.solve_sqa(P.random_problem(0), slices=2, sweeps=20)["status"], ("feasible", "no-feasible-sample"))


class FixReviewSolverTests(unittest.TestCase):
    """Independent review of the fixes for a50df05."""

    def test_money_that_adds_up_to_the_budget_is_within_it(self):
        """The exact binary test put 0.1 + 0.2 over a budget of 0.3, so exhaustive search
        'proved' a problem infeasible that the decimals the caller wrote make feasible."""
        def problem(budget):
            return P.AssignmentProblem.from_json({
                "items": ["a", "b", "c"], "engines": ["x"], "capacity": {"x": 3}, "budget": budget,
                "cost": [["a", "x", 1], ["b", "x", 1], ["c", "x", 1]],
                "spend": [["a", "x", 0.1], ["b", "x", 0.2], ["c", "x", 0]]})
        everything = {"a": "x", "b": "x", "c": "x"}
        self.assertEqual(0.1 + 0.2 > 0.3, True)  # the binary sum the earlier rule compared
        within = problem(0.3)
        self.assertEqual(P.evaluate(within, everything), {"feasible": True, "violations": [], "rules": [],
                                                          "objective": 3.0, "spend": 0.3})
        for name in ("exhaustive", "greedy", "greedy+local-search"):
            with self.subTest(name):
                self.assertEqual(solvers.SOLVERS[name](within, seed=0)["assignment"], everything)
        over = P.evaluate(problem(0.29999999999999993), everything)
        self.assertEqual((over["feasible"], over["rules"]), (False, ["budget"]))

    def test_decimal_money_matches_fractions_of_what_was_written(self):
        """Random problems written in cents, with budgets that equal a sum of spends exactly."""
        rng = random.Random(20261206)
        flips = 0
        for index in range(150):
            items, engines = [f"i{k}" for k in range(rng.randint(2, 4))], ["x", "y", "z"][:rng.randint(1, 3)]
            cost = {(i, e): rng.randint(0, 999) / 100 for i in items for e in engines}
            spend = {pair: rng.randint(1, 99) / 100 for pair in cost}
            pick = {i: rng.choice(engines) for i in items}
            exact = sum(Fraction(round(spend[(i, pick[i])] * 100), 100) for i in items)
            problem = P.AssignmentProblem(items=tuple(items), engines=tuple(engines), cost=cost, spend=spend,
                                          budget=float(exact))
            flips += sum(spend[(i, pick[i])] for i in items) > float(exact)
            with self.subTest(index=index):
                self.assertEqual(P.evaluate(problem, pick)["feasible"], True)
                found = P.exhaustive(problem)
                reference = exact_optimum(problem)
                self.assertEqual(found[0], reference[0])
                self.assertEqual(found[1], float(reference[1]))
        self.assertGreater(flips, 10)  # many of these budgets were broken by the binary sums

class VerifyFixesSolverTests(unittest.TestCase):
    """Independent verification of 5ab95bb."""

    def test_a_result_keeps_the_first_of_equal_bests(self):
        """`_result` documents that the first of equal bests is kept; a `<=` passed every test."""
        tied = P.AssignmentProblem.from_json({"items": ["a", "b"], "engines": ["x", "y"],
                                              "cost": [["a", "x", 1], ["a", "y", 1], ["b", "x", 1], ["b", "y", 1]]})
        result = solvers._result("t", "f", tied, [{"a": "x", "b": "y"}, {"a": "y", "b": "x"}], 0, {})
        self.assertEqual(result["assignment"], {"a": "x", "b": "y"})

    def test_the_budget_message_gives_the_exact_values_compared(self):
        """Floats printed "spend 1.0 exceeds budget 1.0" for an exact excess of 1e-16."""
        p = P.AssignmentProblem.from_json({"items": ["a", "b"], "engines": ["x"],
                                           "cost": [["a", "x", 1], ["b", "x", 1]],
                                           "spend": [["a", "x", 0.5000000000000001], ["b", "x", 0.5]], "budget": 1.0})
        verdict = P.evaluate(p, {"a": "x", "b": "x"})
        self.assertEqual((verdict["feasible"], verdict["violations"]),
                         (False, ["spend 1.0000000000000001 exceeds budget 1.0"]))
        for value, text in ((Fraction(3, 2), "1.5"), (Fraction(-1, 8), "-0.125"), (Fraction(0), "0.0"),
                            (Fraction(10 ** 15), "1000000000000000.0"), (Fraction(1, 10 ** 30), "0." + "0" * 29 + "1")):
            with self.subTest(value=value):
                denominator = 10 ** 40
                self.assertEqual(P._decimal(value.numerator * denominator // value.denominator, denominator), text)
        with self.assertRaises(ValueError):
            P._decimal(1, 3)

    def test_qaoa_ground_states_do_not_depend_on_the_cost_scale(self):
        """An absolute 1e-9 counted all four states as ground states once costs were near 1e-12.

        Verification of 8daa53f: a tolerance relative to the QUBO counted three at 1e-14 and four
        at 1e-15, because the penalty's constant sets its floor.
        """
        for scale in (1.0, 1e-12, 1e12, 1e-14, 1e-15, 1e-300):
            with self.subTest(scale=scale):
                p = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                        cost={("a", "x"): 1 * scale, ("a", "y"): 3 * scale,
                                              ("b", "x"): 3 * scale, ("b", "y"): 1 * scale})
                details = qaoa.solve_qaoa(p, seed=0)["details"]
                self.assertEqual(details["groundStates"], 1)
                self.assertLess(details["groundStateProbability"], 0.5)

    def test_variable_domains_count_in_the_cp_sat_bound(self):
        """Two jobs of about 2**60 passed the bounds and came back MODEL_INVALID, not refused.

        Three jobs, no deadline: seven variables of 0..H and three flags, so the edge is
        H = (2**63 - 1 - 3) // 7. One past it is refused before OR-Tools is imported.
        """
        def problem(horizon):
            base, rest = divmod(horizon, 3)
            return schedule.ScheduleProblem([schedule.Job(f"j{i}", base + (1 if i < rest else 0), (("x", 0),))
                                             for i in range(3)], {"x": 1})
        edge = (2 ** 63 - 1 - 3) // 7
        over = schedule.solve_cpsat(problem(edge + 1), time_limit=5.0)
        self.assertEqual((over["status"], over["details"]["reason"]),
                         ("refused", "the model's variable domains, summed, would exceed int64"))
        self.assertEqual(schedule.solve_cpsat(problem(edge), time_limit=5.0)["status"],
                         "optimal" if HAS_ORTOOLS else "unavailable")

    @unittest.skipUnless(HAS_ORTOOLS, "CP-SAT's validator needs OR-Tools")
    def test_a_model_cp_sat_finds_invalid_is_refused(self):
        """Two jobs at the domain rule's edge: CP-SAT's validator refuses them, so the result is refused."""
        horizon = (2 ** 63 - 1 - 2) // 5
        jobs = [schedule.Job("a", horizon // 2, (("x", 0),)), schedule.Job("b", horizon - horizon // 2, (("x", 0),))]
        result = schedule.solve_cpsat(schedule.ScheduleProblem(jobs, {"x": 1}), time_limit=5.0)
        self.assertEqual(result["status"], "refused")
        self.assertIn("CP-SAT refuses the model", result["details"]["reason"])


class VerifyFixesAgainSolverTests(unittest.TestCase):
    """Independent verification of 8daa53f."""

    def test_exact_energies_follow_the_definition(self):
        """Every bit vector of formulations with load, separations, quotas and slack."""
        checked = 0
        for seed in range(24):
            problem = P.random_problem(seed, items=2 + seed % 3, engines=2 + seed % 2, separations=seed % 2,
                                       quota_slack=seed % 3, load_weight=(0.0, 0.5, 0.3)[seed % 3])
            form = Formulation(problem)
            if form.qubo.n > 12:
                continue
            units, denominator = form.exact_energies()
            with self.subTest(seed=seed, bits=form.qubo.n):
                self.assertEqual([Fraction(u, denominator) for u in units],
                                 [energy_by_definition(form, number) for number in range(1 << form.qubo.n)])
                # The float QUBO is the same polynomial, rounded.
                for number in range(1 << form.qubo.n):
                    bits = [number >> q & 1 for q in range(form.qubo.n)]
                    self.assertAlmostEqual(form.qubo.energy(bits), units[number] / denominator, places=9)
            checked += 1
        self.assertGreater(checked, 12)
        with self.assertRaises(P.ProblemError):
            Formulation(P.random_problem(1, items=8, engines=3)).exact_energies()

    def test_exact_energies_scale_to_a_common_denominator(self):
        """Verification of 4b29f85 (test strength): in every earlier case one denominator, the costs' or the
        penalty's, divided the other, so their larger one could replace their least common multiple."""
        problem = P.AssignmentProblem(items=("a", "b", "c"), engines=("x", "y"),
                                      cost={("a", "x"): 0.25, ("a", "y"): 0.75, ("b", "x"): 1.5, ("b", "y"): 0.25,
                                            ("c", "x"): 0.75, ("c", "y"): 1.25},
                                      capacity={"x": 1, "y": 2}, separate=(("a", "b"),), load_weight=0.5)
        # Costs in quarters; penalties in fifths (10.2 = 51/5), in tenths (7.3) and in quarters (6.25).
        for penalty, expected_denominator in ((10.2, 20), (7.3, 20), (6.25, 4), (None, None)):
            form = Formulation(problem, penalty)
            units, denominator = form.exact_energies()
            with self.subTest(penalty=penalty, bits=form.qubo.n):
                if expected_denominator is not None:
                    self.assertEqual(denominator, expected_denominator)
                self.assertEqual([Fraction(u, denominator) for u in units],
                                 [energy_by_definition(form, number) for number in range(1 << form.qubo.n)])

    def test_exact_energies_take_formulations_up_to_the_bit_limit(self):
        """Mutation check of the verification of 4b29f85 (T9): only a formulation far past the limit (about
        29 bits) was tested, so refusing one of exactly MAX_BRUTE_BITS bits failed no test. A 22-bit
        formulation takes about 30 s, so the limit is lowered to a small formulation's size here."""
        form = Formulation(P.random_problem(3, items=3, engines=2))
        bits = form.qubo.n
        with mock.patch("engineering_os.fiqr.qubo.MAX_BRUTE_BITS", bits):
            self.assertEqual(len(form.exact_energies()[0]), 1 << bits)
        with mock.patch("engineering_os.fiqr.qubo.MAX_BRUTE_BITS", bits - 1):
            with self.assertRaisesRegex(P.ProblemError, f"{bits} bits exceed the brute-force limit {bits - 1}"):
                form.exact_energies()

    def test_qaoa_ground_states_are_counted_exactly(self):
        """A relative tolerance merged states 1e-13 apart and counted a budget breaker as a ground state;
        removing it split decimal ties."""
        near = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                   cost={("a", "x"): 1.0, ("a", "y"): 1.0000000000001, ("b", "x"): 5.0, ("b", "y"): 2.0},
                                   spend={("a", "x"): 0, ("a", "y"): 0.5, ("b", "x"): 0, ("b", "y"): 0.5}, budget=0.5)
        details = qaoa.solve_qaoa(near, seed=0, restarts=1, max_evals=10, shots=16)["details"]
        self.assertEqual((details["groundStates"], details["groundStateFeasible"]), (1, True))
        # 0.1 + 0.2 and 0.3 + 0.0 are equal decimals; their float QUBO energies differ in the last places.
        tie = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                  cost={("a", "x"): 0.1, ("a", "y"): 0.3, ("b", "x"): 0.0, ("b", "y"): 0.2},
                                  capacity={"x": 1, "y": 1})
        self.assertEqual(qaoa.solve_qaoa(tie, seed=0)["details"]["groundStates"], 2)
        self.assertEqual(exact_ground_states(tie), 2)
        for seed in (12, 3, 7):
            base = P.random_problem(seed, items=3, engines=2, separations=1, quota_slack=0, load_weight=0.5)
            for scale in (1.0, 1e-12, 1e-14):
                small = P.AssignmentProblem(items=base.items, engines=base.engines,
                                            cost={pair: value * scale for pair, value in base.cost.items()},
                                            capacity=base.capacity, separate=base.separate,
                                            load_weight=base.load_weight * scale)
                with self.subTest(seed=seed, scale=scale):
                    details = qaoa.solve_qaoa(small, seed=0, restarts=1, max_evals=20, shots=16)["details"]
                    self.assertEqual(details["groundStates"], exact_ground_states(small))

    def test_a_ground_state_that_breaks_the_budget_is_reported(self):
        """Verification of 4b29f85 (SOL-1): no test had a ground state that breaks the budget, which the QUBO
        does not encode, so `groundStateFeasible = True`, or `any` for `all`, survived every test."""
        def problem(cost):
            return P.AssignmentProblem(items=("a", "b"), engines=("x", "y"), cost=cost,
                                       spend={("a", "x"): 1.0, ("a", "y"): 0, ("b", "x"): 1.0, ("b", "y"): 0}, budget=1.0,
                                       capacity={"x": 2, "y": 2})
        # The one cheapest assignment puts both items on x and spends 2.0 against a budget of 1.0.
        unique = problem({("a", "x"): 1.0, ("a", "y"): 2.0, ("b", "x"): 1.0, ("b", "y"): 2.0})
        # Two cheapest assignments: both on x (over budget) and a on y (within it).
        tie = problem({("a", "x"): 1.0, ("a", "y"): 1.0, ("b", "x"): 1.0, ("b", "y"): 2.0})
        for name, case, expected in (("unique", unique, (1, False)), ("tie", tie, (2, False))):
            with self.subTest(case=name):
                details = qaoa.solve_qaoa(case, seed=0, restarts=1, max_evals=10, shots=16)["details"]
                self.assertEqual((details["groundStates"], details["groundStateFeasible"]), expected)
                self.assertEqual(exact_ground_states(case), expected[0])

    def test_a_budget_needs_the_spend_of_every_eligible_pair(self):
        """Codex review of 09c9e17: a missing spend counted as 0, so with one task eligible for two engines,
        a spend of 0.75 for the first alone and a budget of 0.50, the unpriced engine was returned as optimal
        with a spend of 0.0. A budget now needs the spend of each eligible pair; an explicit 0 is one."""
        def problem(spend, budget=0.5):
            return P.AssignmentProblem(items=("t",), engines=("x", "y"), cost={("t", "x"): 1.0, ("t", "y"): 2.0},
                                       spend=spend, budget=budget)
        for spend in ({("t", "x"): 0.75}, {("t", "y"): 0.75}, {}):
            with self.subTest(spend=spend), self.assertRaisesRegex(P.ProblemError, "^a budget needs the spend of each pair$"):
                problem(spend)
        priced = problem({("t", "x"): 0.75, ("t", "y"): 0.75})
        self.assertEqual(solvers.solve_exhaustive(priced)["status"], "infeasible")
        free = problem({("t", "x"): 0.75, ("t", "y"): 0})
        result = solvers.solve_exhaustive(free)
        self.assertEqual((result["status"], result["assignment"]), ("optimal", {"t": "y"}))
        self.assertEqual(P.evaluate(free, {"t": "y"})["spend"], 0.0)
        # Without a budget a partial table is still read, and a pair not eligible needs no spend.
        self.assertEqual(problem({("t", "x"): 0.75}, budget=None).spend, {("t", "x"): 0.75})
        one = P.AssignmentProblem(items=("t",), engines=("x", "y"), cost={("t", "x"): 1.0}, spend={("t", "x"): 0.25},
                                  budget=0.5)
        self.assertEqual(solvers.solve_exhaustive(one)["assignment"], {"t": "x"})

    def test_a_penalty_that_overflows_the_qubo_is_refused(self):
        """Verification of 4b29f85 (SOL-2): a finite penalty of 1e308 made coefficients infinite, and QAOA,
        annealing and tempering raised OverflowError instead of refusing it."""
        p = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                cost={("a", "x"): 1.0, ("a", "y"): 3.0, ("b", "x"): 2.0, ("b", "y"): 5.0},
                                capacity={"x": 1, "y": 1})
        for penalty in (1e308, 1e300, sys.float_info.max):
            with self.subTest(penalty=penalty):
                with self.assertRaisesRegex(P.ProblemError, "coefficients sum past 1e\\+300"):
                    Formulation(p, penalty)
                for solve in (lambda: qaoa.solve_qaoa(p, seed=0, restarts=1, max_evals=10, shots=16, penalty=penalty),
                              lambda: solvers.solve_annealing(p, seed=0, sweeps=5, restarts=1, penalty=penalty),
                              lambda: solvers.solve_tempering(p, seed=0, sweeps=5, replicas=2, penalty=penalty)):
                    with self.assertRaises(P.ProblemError):
                        solve()
        # A large penalty within the limit is accepted, and the exact energies still find one ground state.
        form = Formulation(p, 1e200)
        self.assertLessEqual(sum(abs(v) for v in (form.qubo.offset, *form.qubo.linear, *form.qubo.quadratic.values())),
                             1e300)
        self.assertEqual(qaoa.solve_qaoa(p, seed=0, restarts=1, max_evals=10, shots=16, penalty=1e200)["details"]
                         ["groundStates"], 1)

    def test_a_penalty_past_the_float_range_or_the_weight_limit_is_refused(self):
        """Verification of 5e86870: an integer or Fraction penalty past the float range raised
        OverflowError (SOL-R10-1), and no test showed that the limit sums every coefficient: without the
        offset, or the quadratic terms, or with the largest coefficient in place of the sum, every test
        passed (SOL-R10-4).

        Verification of 79a47a0 (SOL-R11-2): the refusal said these must be 'a positive finite number',
        which they are; it now names the float range, which they and a Fraction that rounds to 0.0 miss."""
        p = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                cost={("a", "x"): 1.0, ("a", "y"): 3.0, ("b", "x"): 2.0, ("b", "y"): 5.0},
                                capacity={"x": 1, "y": 1})
        for penalty in (10 ** 309, Fraction(10 ** 400), Fraction(1, 10 ** 400)):
            with self.subTest(penalty=penalty):
                with self.assertRaisesRegex(P.ProblemError,
                                            "^penalty must be a positive finite number within the float range$"):
                    Formulation(p, penalty)
                for solve in (lambda: qaoa.solve_qaoa(p, seed=0, restarts=1, max_evals=10, shots=16, penalty=penalty),
                              lambda: solvers.solve_annealing(p, seed=0, sweeps=5, restarts=1, penalty=penalty),
                              lambda: solvers.solve_tempering(p, seed=0, sweeps=5, replicas=2, penalty=penalty),
                              lambda: solvers.solve_sqa(p, seed=0, sweeps=5, slices=2, penalty=penalty)):
                    with self.assertRaisesRegex(P.ProblemError, "penalty must be a positive finite number"):
                        solve()
        # Each item alone on an engine of capacity 0: the penalty's linear terms cancel, so the offset
        # (8 * 1e308, which is inf) is the whole weight.
        items, engines = tuple(f"i{k}" for k in range(8)), tuple(f"e{k}" for k in range(8))
        alone = P.AssignmentProblem(items=items, engines=engines, cost={pair: 1.0 for pair in zip(items, engines)},
                                    capacity={engine: 0 for engine in engines})
        # One item on 16 engines: 120 quadratic terms of 2 * lam, against 16 linear terms and the offset of
        # lam each. At lam = 1e298 the sum (about 2.6e300) passes 1e300; the largest term and the linear
        # terms with the offset (1.7e299) do not.
        engines16 = tuple(f"e{k}" for k in range(16))
        wide = P.AssignmentProblem(items=("a",), engines=engines16, cost={("a", engine): 1.0 for engine in engines16})
        # One item on one engine: the offset and the linear term are lam each, so at 6e299 only their sum
        # (1.2e300) passes 1e300.
        single = P.AssignmentProblem(items=("a",), engines=("x",), cost={("a", "x"): 1.0})
        for problem, penalty in ((alone, 1e308), (wide, 1e298), (single, 6e299)):
            with self.subTest(penalty=penalty):
                with self.assertRaisesRegex(P.ProblemError, "coefficients sum past 1e\\+300"):
                    Formulation(problem, penalty)
        self.assertEqual(Formulation(single, 4e299).penalty, 4e299)
        # Test-strength lens of the verification of 5e86870 (TS-04): the limit's edge, where `p`'s coefficient
        # magnitudes sum to 30 times the penalty (offset 4, linear 10, quadratic 16), and a problem whose
        # coefficients, added with their signs in order, reach -inf at 5e307 (large negative linear terms
        # follow the offset), so a sum without abs() let it through and QAOA and the annealers overflowed.
        self.assertEqual(Formulation(p, 3.3333333e298).penalty, 3.3333333e298)
        with self.assertRaisesRegex(P.ProblemError, "coefficients sum past 1e\\+300"):
            Formulation(p, 3.3333334e298)
        mixed = P.random_problem(1, items=2, engines=3)
        for solve in (lambda: Formulation(mixed, 5e307),
                      lambda: qaoa.solve_qaoa(mixed, seed=0, restarts=1, max_evals=10, shots=16, penalty=5e307),
                      lambda: solvers.solve_annealing(mixed, seed=0, sweeps=5, restarts=1, penalty=5e307),
                      lambda: solvers.solve_tempering(mixed, seed=0, sweeps=5, replicas=2, penalty=5e307)):
            with self.assertRaisesRegex(P.ProblemError, "coefficients sum past 1e\\+300"):
                solve()
        form = Formulation(wide, 1e297)
        q = form.qubo
        self.assertLess(max(abs(v) for v in (q.offset, *q.linear, *q.quadratic.values())) * 50, 1e300)
        self.assertGreater(sum(abs(v) for v in q.quadratic.values()), 10 * sum(abs(v) for v in (q.offset, *q.linear)))

    def test_annealing_temperatures_stay_within_the_float_range(self):
        """Verification of 5e86870 (SOL-R10-2): annealing and tempering step geometrically between the
        penalty and a cold temperature, so a tiny or subnormal penalty made temperatures 0
        (ZeroDivisionError), and a penalty near the limit over a tiny cost made them inf while the result
        reported hot = penalty. Each case below breaks one bound only.

        Verification of 79a47a0 (SOL-R11-1, SOL-R11-4): requiring each ratio to be at least the smallest
        normal float refused (one, 1e299), whose temperatures are all normal floats, and no case sat on a
        bound, so > in place of >= passed. The bounds are now hot >= the smallest normal float and both
        ratios finite; the cases below sit on each bound and one step past it."""
        def two(scale):
            return P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                       cost={("a", "x"): 1.0 * scale, ("a", "y"): 3.0 * scale,
                                             ("b", "x"): 2.0 * scale, ("b", "y"): 5.0 * scale},
                                       capacity={"x": 1, "y": 1})
        one = P.AssignmentProblem(items=("a",), engines=("x",), cost={("a", "x"): 1e-12})
        tiny = sys.float_info.min
        self.assertEqual(solvers._temperatures(Formulation(one, 1.0))[1], 1e-9)
        self.assertEqual(solvers._temperatures(Formulation(two(1e3), 1.0))[1], 27.5)
        # The largest penalty whose ratio to a cold temperature of 1e-9 is finite, and the smallest whose
        # inverse ratio to 27.5 is: each is accepted and the next float past it refused.
        largest = math.nextafter(sys.float_info.max * 1e-9, math.inf)
        while not math.isfinite(largest / 1e-9):
            largest = math.nextafter(largest, 0)
        smallest = 27.5 / sys.float_info.max
        while not math.isfinite(27.5 / smallest):
            smallest = math.nextafter(smallest, math.inf)
        self.assertTrue(math.isinf(math.nextafter(largest, math.inf) / 1e-9))
        self.assertTrue(math.isinf(27.5 / math.nextafter(smallest, 0)))
        # Verification of ed80f0c (SOL-R12-2, SOL-R12-3): the refusal was matched by a fragment, and a
        # subnormal penalty, refused for being subnormal, was said to give a ladder outside the float
        # range. Each refusal is now compared whole, and a subnormal penalty has its own.
        ladder = ((two(1e10), 1e-300),  # cold / hot is inf
                  (one, 4e299),         # hot / cold is inf
                  (one, math.nextafter(largest, math.inf)),  # hot / cold is just past the largest float
                  (two(1e3), math.nextafter(smallest, 0)))   # cold / hot is just past the largest float
        subnormal = ((one, math.nextafter(tiny, 0)),  # the largest subnormal, with both ratios finite
                     (one, 1e-310),                   # a subnormal penalty, with both ratios finite
                     (two(1e3), 5e-324))              # the reproducer's ZeroDivisionError
        # The first two have both ratios to their cold temperature of 1e-9 finite: only the floor refuses them.
        self.assertTrue(all(math.isfinite(penalty / 1e-9) and math.isfinite(1e-9 / penalty)
                            for _, penalty in subnormal[:2]))
        for problem, penalty in ladder + subnormal:
            cold = solvers._temperatures(Formulation(problem, 1.0))[1]
            if penalty < tiny:
                expected = (f"the penalty {penalty!r} is below the smallest normal float, {tiny!r}: annealing "
                            "and tempering use it as a temperature, and need it normal")
            else:
                expected = (f"the penalty {penalty!r} and the cold temperature {cold!r} give a temperature ladder "
                            "outside the float range: each divided by the other must be finite")
            for solve in (solvers.solve_annealing, solvers.solve_tempering):
                with self.subTest(penalty=penalty, solver=solve.__name__):
                    with self.assertRaises(P.ProblemError) as refused:
                        solve(problem, seed=0, sweeps=3, penalty=penalty)
                    self.assertEqual(str(refused.exception), expected)
        # Verification of ed80f0c (TS12-05): `largest` over 1e-9 is one float below the largest float, so a
        # bound of < in place of <= passed. Over these cold temperatures each ratio is the largest float itself.
        def single(cost):
            return P.AssignmentProblem(items=("a",), engines=("x",), cost={("a", "x"): cost})
        hot_over_cold = (single(1.242e-7), 2.2327348734989957e+299)  # cold 1.2419999999999998e-09
        cold_over_hot = (single(399.99999999999994), tiny)            # cold 3.9999999999999996
        for (problem, penalty), ratio in ((hot_over_cold, lambda hot, cold: hot / cold),
                                          (cold_over_hot, lambda hot, cold: cold / hot)):
            cold = solvers._temperatures(Formulation(problem, 1.0))[1]
            self.assertEqual(ratio(penalty, cold), sys.float_info.max)
            self.assertTrue(math.isinf(ratio(math.nextafter(penalty, math.inf), cold)) or
                            math.isinf(ratio(math.nextafter(penalty, 0), cold)))
        # On and just inside the bounds, every temperature used is finite and above zero, and hot is the
        # penalty. (one, 1e299) has cold / hot below the smallest normal float and was refused by 79a47a0.
        for problem, penalty in ((one, 1e298), (one, 1e299), (one, largest), (two(1e3), smallest),
                                 (two(1e3), 1e-300), (one, 3e-308), (one, tiny), hot_over_cold, cold_over_hot):
            for solve, size in ((solvers.solve_annealing, {"restarts": 1}), (solvers.solve_tempering, {"replicas": 4})):
                with self.subTest(penalty=penalty, solver=solve.__name__):
                    seen = []
                    sweep = solvers._Chain.sweep
                    with mock.patch.object(solvers._Chain, "sweep", lambda chain, t: (seen.append(t), sweep(chain, t))):
                        result = solve(problem, seed=0, sweeps=3, penalty=penalty, **size)
                    self.assertTrue(seen and all(0 < t < math.inf and 0 < 1 / t < math.inf for t in seen), seen)
                    self.assertEqual(result["params"]["hot"], penalty)

    def test_best_energy_is_the_qubo_energy_of_returned_bits(self):
        """Verification of 79a47a0 (SOL-R11-3): annealing, tempering and SQA reported the chain's running
        energy, a float sum that drifts. With costs of 1e15 over a tiny penalty it drifted to values far
        below every energy of the QUBO. bestEnergy is now the QUBO energy of the best bits read out."""
        items, engines = tuple(f"i{k}" for k in range(8)), tuple(f"e{k}" for k in range(4))
        cost = {(i, e): 1e15 * (1 + (k % 7)) / 7 for k, (i, e) in enumerate((i, e) for i in items for e in engines)}
        problem = P.AssignmentProblem(items=items, engines=engines, cost=cost, capacity={e: 2 for e in engines},
                                      separate=(("i0", "i1"), ("i2", "i3")), load_weight=1e15)
        runs = ((solvers.solve_annealing, {"sweeps": 20, "restarts": 2}),
                (solvers.solve_tempering, {"sweeps": 20, "replicas": 3}),
                (solvers.solve_sqa, {"sweeps": 5, "slices": 3}))
        drifted, tells = 0, dict.fromkeys((solve.__name__ for solve, _ in runs), False)
        for penalty in (3e-295, None):
            form = Formulation(problem, penalty)
            lowest = form.qubo.offset + math.fsum(min(0.0, v) for v in form.qubo.linear) + \
                math.fsum(min(0.0, v) for v in form.qubo.quadratic.values())
            for solve, size in runs:
                with self.subTest(penalty=penalty, solver=solve.__name__):
                    read, running = [], []
                    decoded = solvers._decoded
                    quench = solvers._Chain.quench
                    def record(chain):
                        quench(chain)
                        running.append(chain.energy)
                    with mock.patch.object(solvers, "_decoded", lambda f, bits: (read.append(f.qubo.energy(bits)),
                                                                                 decoded(f, bits))[1]), \
                            mock.patch.object(solvers._Chain, "quench", record):
                        best = solve(problem, seed=0, penalty=penalty, **size)["details"]["bestEnergy"]
                    self.assertEqual(best, min(read))
                    self.assertGreaterEqual(best, lowest)
                    drifted += any(r < lowest for r in running)
                    tells[solve.__name__] |= min(running) != min(read)
        # The running energies did drift below every energy of the QUBO, so the case above can tell.
        self.assertGreater(drifted, 0)
        # Verification of ed80f0c (TS12-07): that count was summed over the solvers, and SQA drifts only in
        # the run at the default penalty. Each solver must have a run where the running energy it would have
        # reported differs from the QUBO energy of the bits it read out.
        self.assertEqual(tells, dict.fromkeys(tells, True))

    def test_best_energy_counts_the_quench_and_the_best_snapshot(self):
        """Verification of ed80f0c (SOL-R12-1): the case above could not tell when annealing read its
        energy before the quench, or when tempering left its best snapshot out of bestEnergy, because
        there the quench never moved annealing's best restart and the snapshot never beat a quenched
        chain. Here one sweep at the hot end leaves annealing far from a minimum, and the quench, which
        flips one bit at a time and so cannot move an item between engines, leaves tempering's chains on
        an engine about 4e-13 dearer than the one its snapshot holds. (Verification of 63d89e4, TS13-05:
        this docstring credited the quench's threshold, on which the case does not depend.)"""
        items, engines = ("a", "b", "c"), ("x", "y", "z")
        cost = {(i, e): float(1 + (k * 5) % 7) for k, (i, e) in enumerate((i, e) for i in items for e in engines)}
        rough = P.AssignmentProblem(items=items, engines=engines, cost=cost, capacity={e: 1 for e in engines})
        flat = P.AssignmentProblem(items=("i0",), engines=("e0", "e1", "e2"),
                                   cost={("i0", "e0"): 9.880369779400588e-14, ("i0", "e1"): 8.004523514958085e-13,
                                         ("i0", "e2"): 5.203392694643139e-13},
                                   capacity={"e1": 0}, load_weight=0.5)
        decoded, quench = solvers._decoded, solvers._Chain.quench
        # Verification of 63d89e4 (SOLR13-1): tempering reading its energy before the quench passed, as no
        # case had its quench lower a chain below the snapshot. The third case does: one sweep of two
        # replicas on the rough problem.
        for problem, solve, size in ((rough, solvers.solve_annealing, {"sweeps": 1, "restarts": 2}),
                                     (flat, solvers.solve_tempering, {"sweeps": 6, "replicas": 4}),
                                     (rough, solvers.solve_tempering, {"sweeps": 1, "replicas": 2})):
            with self.subTest(solver=solve.__name__, size=size):
                form = Formulation(problem)
                read, before = [], []
                def record(chain):
                    before.append(form.qubo.energy(chain.bits))
                    quench(chain)
                with mock.patch.object(solvers, "_decoded", lambda f, bits: (read.append(f.qubo.energy(bits)),
                                                                             decoded(f, bits))[1]), \
                        mock.patch.object(solvers._Chain, "quench", record):
                    best = solve(problem, seed=0, **size)["details"]["bestEnergy"]
                self.assertEqual(best, min(read))
                if solve is solvers.solve_annealing:
                    # The quench lowered every restart's best: its energy before the quench is above it.
                    self.assertGreater(min(before), min(read))
                elif problem is flat:
                    # The last bits read are the best snapshot, below every quenched chain.
                    self.assertLess(read[-1], min(read[:-1]))
                else:
                    # Only the quench reaches the best: every chain before it, and the snapshot, are above it.
                    self.assertGreater(min(before + [read[-1]]), min(read))

    def test_the_quench_takes_only_steps_that_lower_the_energy_by_more_than_1e_12(self):
        """Verification of 63d89e4 (TS13-05): no test pinned the quench's threshold, so moving it to 0, 1e-13
        or 1e-11 passed, though each changes results. The threshold is a choice: a smaller step is within
        the rounding of the local fields, which a chain updates one flip at a time. From no assignment, the
        one item's first step lowers the energy by the penalty."""
        problem = P.AssignmentProblem(items=("a",), engines=("x", "y"), cost={("a", "x"): 0.0, ("a", "y"): 0.0})
        for penalty, moves in ((5e-13, False), (1e-12, False), (math.nextafter(1e-12, math.inf), True), (5e-12, True)):
            with self.subTest(penalty=penalty):
                form = Formulation(problem, penalty)
                chain = solvers._Chain(form.qubo, form.qubo.neighbours(), random.Random(0), bits=[0] * form.qubo.n)
                chain.quench()
                self.assertEqual(sum(chain.bits), 1 if moves else 0)

    def test_tempering_keeps_the_first_state_that_reaches_its_lowest_energy(self):
        """Verification of 63d89e4 (TS13-06): no test pinned the strict comparison of tempering's best
        snapshot. With a penalty of 1.0 against a cost of 1.0, the item on its cheaper engine and no
        assignment both have energy 1. The snapshot keeps the first state at the lowest energy, which here
        is the plan; keeping the last, as `<=` would, returned no feasible sample for 16 of these seeds."""
        problem = P.AssignmentProblem(items=("a",), engines=("x", "y"), cost={("a", "x"): 1.0, ("a", "y"): 2.0})
        for seed in range(40):
            with self.subTest(seed=seed):
                result = solvers.solve_tempering(problem, seed=seed, sweeps=2, replicas=1, penalty=1.0)
                self.assertEqual((result["status"], result["assignment"]), ("feasible", {"a": "x"}))

    def test_the_budget_message_is_exact_for_any_decimal_denominator(self):
        """Every earlier case had a power-of-10 denominator, where min and max of the twos and fives agree."""
        p = P.AssignmentProblem(items=("a", "b"), engines=("x",), cost={("a", "x"): 1, ("b", "x"): 1},
                                spend={("a", "x"): 0.5, ("b", "x"): 0.75}, budget=1.0)
        self.assertEqual(P.evaluate(p, {"a": "x", "b": "x"})["violations"], ["spend 1.25 exceeds budget 1.0"])
        for units, denominator, text in ((5, 4, "1.25"), (1, 8, "0.125"), (3, 20, "0.15"), (7, 50, "0.14"),
                                         (1, 1024, "0.0009765625"), (-3, 16, "-0.1875"), (8, 4, "2.0")):
            with self.subTest(denominator=denominator):
                self.assertEqual(P._decimal(units, denominator), text)
                self.assertEqual(decimal.Decimal(text), decimal.Decimal(units) / decimal.Decimal(denominator))

    def test_deadlines_count_in_the_cp_sat_domain_bound(self):
        """No test had a deadline, so dropping the deadline term from the domain sum passed.

        Two jobs with deadlines on one engine: seven variables of 0..H and two flags. At
        H = (2**63 - 1 - 3) // 7 + 1 the sum passes int64; without the deadlines' two it would not.
        """
        horizon = (2 ** 63 - 1 - 3) // 7 + 1
        lengths = (horizon // 2, horizon - horizon // 2)
        jobs = [schedule.Job(name, length, (("x", 0),), deadline=length) for name, length in zip("ab", lengths)]
        result = schedule.solve_cpsat(schedule.ScheduleProblem(jobs, {"x": 1}), time_limit=5.0)
        self.assertEqual((result["status"], result["details"]["reason"]), ("refused", DOMAIN_REASON))


    def test_sweeps_restarts_and_replicas_are_whole_numbers_of_at_least_one(self):
        """Verification of ed80f0c (SOL-R12-4): tempering with no sweeps decoded no bits and raised TypeError,
        annealing with no restarts reported an energy of inf, which JSON cannot hold, and 1.5 sweeps raised
        TypeError. Each is now refused as the solvers refuse their other parameters."""
        problem = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                      cost={("a", "x"): 1.0, ("a", "y"): 3.0, ("b", "x"): 2.0, ("b", "y"): 5.0},
                                      capacity={"x": 1, "y": 1})
        for solve, name in ((solvers.solve_annealing, "sweeps"), (solvers.solve_annealing, "restarts"),
                            (solvers.solve_tempering, "sweeps"), (solvers.solve_tempering, "replicas"),
                            (solvers.solve_sqa, "sweeps")):
            for value in (0, -1, True, 1.5, "3", None):
                with self.subTest(solver=solve.__name__, name=name, value=value):
                    with self.assertRaises(P.ProblemError) as refused:
                        solve(problem, seed=0, **{name: value})
                    self.assertEqual(str(refused.exception), f"{name} must be a plain int of at least 1")
        # At the bound, one of each, the result is a plan whose figures JSON can hold.
        for solve, size in ((solvers.solve_annealing, {"sweeps": 1, "restarts": 1}),
                            (solvers.solve_tempering, {"sweeps": 1, "replicas": 1}),
                            (solvers.solve_sqa, {"sweeps": 1})):
            with self.subTest(solver=solve.__name__, size=size):
                result = solve(problem, seed=0, **size)
                json.dumps(result, allow_nan=False)
                self.assertTrue(math.isfinite(result["details"]["bestEnergy"]))
                self.assertEqual({key: result["params"][key] for key in size}, size)

    def test_a_penalty_is_a_real_number(self):
        """Verification of ed80f0c (SOL-R12-4): float() read the string "2.5" and True as penalties, and
        raised a bare ValueError or TypeError for other values. Decimal and Fraction penalties are read."""
        problem = P.AssignmentProblem(items=("a",), engines=("x", "y"), cost={("a", "x"): 1.0, ("a", "y"): 2.0})
        for penalty in ("2.5", "x", True, False, [2.0], {}, b"2", 1 + 0j, object()):
            with self.subTest(penalty=penalty):
                with self.assertRaises(P.ProblemError) as refused:
                    Formulation(problem, penalty)
                self.assertEqual(str(refused.exception), PENALTY_RANGE)
        for penalty, read in ((decimal.Decimal("2.5"), 2.5), (Fraction(5, 2), 2.5), (3, 3.0), (2.5, 2.5)):
            with self.subTest(penalty=penalty):
                self.assertEqual(Formulation(problem, penalty).penalty, read)
        # Verification of 63d89e4 (SOLR13-2): a signalling NaN raised a bare ValueError in float().
        for penalty in (decimal.Decimal("NaN"), decimal.Decimal("sNaN"), decimal.Decimal("-sNaN"),
                        decimal.Decimal("Infinity"), decimal.Decimal("1e400"), decimal.Decimal("-1"),
                        decimal.Decimal(0)):
            with self.subTest(penalty=penalty), self.assertRaises(P.ProblemError) as refused:
                Formulation(problem, penalty)
            self.assertEqual(str(refused.exception), PENALTY_RANGE)

    def test_counts_temperatures_and_fields_are_checked_before_a_solver_runs(self):
        """Verification of 63d89e4 (SOLR13-3, SOLR13-4): a count was read through int(), so an int subclass
        or an IntEnum passed, QAOA with no restarts raised TypeError, and SQA's temperature and fields were
        not checked: 0, a negative value or NaN raised ZeroDivisionError, TypeError or ValueError, or gave a
        result JSON cannot hold. A count must now be a plain int, a temperature or field a positive finite int
        or float, and the coupling between slices a float at every step."""
        class Count(int):
            pass

        class Level(enum.IntEnum):
            ONE = 1

        problem = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                      cost={("a", "x"): 1.0, ("a", "y"): 3.0, ("b", "x"): 2.0, ("b", "y"): 5.0},
                                      capacity={"x": 1, "y": 1})
        for solve, name, least, extra in ((solvers.solve_annealing, "sweeps", 1, {}),
                                          (solvers.solve_annealing, "restarts", 1, {}),
                                          (solvers.solve_tempering, "sweeps", 1, {}),
                                          (solvers.solve_tempering, "replicas", 1, {}),
                                          (solvers.solve_sqa, "sweeps", 1, {}),
                                          (solvers.solve_sqa, "slices", 2, {"sweeps": 1}),
                                          (qaoa.solve_qaoa, "restarts", 1, {"shots": 16, "max_evals": 5})):
            for value in (Count(3), Level.ONE, least - 1, float(least), True, None):
                with self.subTest(solver=solve.__name__, name=name, value=value):
                    with self.assertRaises(P.ProblemError) as refused:
                        solve(problem, seed=0, **extra, **{name: value})
                    self.assertEqual(str(refused.exception), f"{name} must be a plain int of at least {least}")
            with self.subTest(solver=solve.__name__, name=name, value=least):
                result = solve(problem, seed=0, **extra, **{name: least})
                json.dumps(result, allow_nan=False)
                self.assertIn(result["status"], ("feasible", "no-feasible-sample"))
                self.assertIs(type(result["params"][name]), int)
        # Verification of d1cad33 (SOLR14-01, SOLR14-03): an int past the float range passed, then raised
        # OverflowError, or ValueError while its refusal was written. It is refused like the rest.
        largest = sys.float_info.max
        for name in ("temperature", "gamma_start", "gamma_end"):
            for value in (0, 0.0, -0.02, -math.inf, math.nan, math.inf, True, "1", Fraction(1, 2),
                          decimal.Decimal(1), None, 10 ** 400, 10 ** 5000, int(largest) + 1, -(10 ** 400)):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(P.ProblemError) as refused:
                        solvers.solve_sqa(problem, seed=0, sweeps=2, **{name: value})
                    self.assertEqual(str(refused.exception), f"{name} must be a positive int or float within the float range")
        # A temperature so high that the coupling leaves the float range at one step is refused with the
        # step's field: at the first step, or at the last for the 5e-324 field. 10**308 is an int within the
        # float range whose product with 16 slices is not.
        # A plain integer field is normalized before it is displayed in the refusal.
        for size, field in (({"temperature": 1e306}, 3.0), ({"temperature": 1e306, "gamma_start": 3}, 3.0),
                            ({"temperature": 10 ** 308}, 3.0),
                            ({"temperature": int(largest)}, 3.0),
                            ({"temperature": 3e305, "gamma_end": 5e-324}, 5e-324)):
            with self.subTest(size=size):
                with self.assertRaises(P.ProblemError) as refused:
                    solvers.solve_sqa(problem, seed=0, sweeps=2, **size)
                temperature = size.get("temperature", 0.02)
                self.assertEqual(str(refused.exception),
                                 f"the field {field!r} over 16 slices at the temperature {temperature!r} "
                                 "gives a coupling between slices outside the float range")
        # Near those bounds, with int temperatures and fields, and with fields so far apart that their ratio
        # or gamma / (P T) leaves the float range (SOLR14-02: these were refused at a field of 0.0 the schedule
        # never reaches, or ran at a field of inf), the result is one JSON can hold. Three sweeps put a step
        # between the ends.
        for size in ({"temperature": 1e300}, {"temperature": 5e-324}, {"gamma_start": 1e308, "gamma_end": 1e308},
                     {"gamma_start": 1e-300, "gamma_end": 1e-300, "temperature": 1.0},
                     {"temperature": 1, "gamma_start": 3, "gamma_end": 1},
                     {"gamma_start": 1e300, "gamma_end": 1e-300}, {"gamma_start": 1e-300, "gamma_end": 1e300},
                     {"gamma_start": 1e-300, "gamma_end": 5e-324, "temperature": 1.0},
                     {"temperature": 1e305, "gamma_end": 5e-324}, {"gamma_start": int(largest)},
                     {"gamma_start": largest, "gamma_end": 5e-324}):
            with self.subTest(size=size):
                result = solvers.solve_sqa(problem, seed=0, sweeps=3, **size)
                json.dumps(result, allow_nan=False)
                self.assertEqual(result["status"], "feasible")
                self.assertTrue(math.isfinite(result["details"]["bestEnergy"]))
                self.assertEqual(result["params"]["gammaStart"], size.get("gamma_start", 3.0))

    def test_the_field_schedule_runs_geometrically_between_its_ends(self):
        """Verification of d1cad33 (SOLR14-02): the schedule divided one field by the other, which underflowed
        to 0.0 or overflowed to inf when they were far apart. With 1e300 to 1e-300 every step after the first
        ran at a field of 0.0, and with 1e-300 to 1e300 at a field of inf, where the schedule has 1.0 halfway.
        Each field now starts and ends at the two given and lies between them, geometrically."""
        largest, tiny = sys.float_info.max, 5e-324
        # (1e3, 1e-318): their ratio is subnormal, so dividing them loses digits (a halfway field off by 1e-3).
        for start, end in ((3.0, 1e-3), (1e300, 1e-300), (1e-300, 1e300), (largest, tiny), (tiny, largest),
                           (2.0, 2.0), (1e-3, 3.0), (1e3, 1e-318), (1e-318, 1e3)):
            for sweeps in (1, 2, 3, 8, 301):
                with self.subTest(start=start, end=end, sweeps=sweeps):
                    fields = list(solvers._fields(start, end, sweeps))
                    self.assertEqual(len(fields), sweeps)
                    self.assertEqual(fields[0], start)
                    self.assertEqual(fields[-1], end if sweeps > 1 else start)
                    self.assertTrue(all(min(start, end) <= field <= max(start, end) for field in fields))
                    for step, field in enumerate(fields):
                        exact = math.log(start) + step / max(1, sweeps - 1) * (math.log(end) - math.log(start))
                        if field >= sys.float_info.min and math.exp(exact) >= sys.float_info.min:
                            self.assertAlmostEqual(math.log(field), exact, delta=1e-12 * max(1.0, abs(exact)))
        self.assertEqual(list(solvers._fields(1e-300, 1e300, 3))[1], 1.0)
        self.assertEqual(list(solvers._fields(1e300, 1e-300, 3))[1], 1.0)
        # Where the ratio of the ends is a normal float, each field is the one d1cad33 computed, to the last
        # bit, so a seeded run gives the same result as it did there.
        for start, end in ((3.0, 1e-3), (1e-3, 3.0), (2.0, 2.0), (3.0, 0.5)):
            fields = list(solvers._fields(start, end, 301))
            self.assertEqual(fields[1:-1], [start * (end / start) ** (step / 300) for step in range(1, 300)])

    def test_the_trotter_coupling_does_not_underflow(self):
        """Verification of d1cad33 (SOLR14-02): gamma / (P T) underflowed to 0 when the field was tiny next to
        P T, and ln tanh of it raised ValueError, so finite couplings (373.6 for a field of 5e-324 at T = 1
        over 16 slices) were refused as outside the float range. Below and above the 1e-8 where the logs take
        over, the coupling matches -(T/2) ln tanh(gamma / (P T)) computed with 60 digits."""
        context = decimal.Context(prec=60)

        def exact(gamma, temperature, slices):
            x = context.divide(decimal.Decimal(gamma), context.multiply(decimal.Decimal(slices), decimal.Decimal(temperature)))
            if x < decimal.Decimal("1e-15"):
                tanh = context.subtract(x, context.divide(context.power(x, 3), 3))
            else:
                e = context.exp(context.multiply(2, x))
                tanh = context.divide(context.subtract(e, 1), context.add(e, 1))
            return float(context.multiply(decimal.Decimal(temperature) / -2, context.ln(tanh)))

        # Past an x of about 1, ln tanh x is near 0 and float tanh loses digits to it, as it did before this
        # change, so the cases stay below.
        for gamma, temperature, slices in ((0.32, 0.02, 16), (3.2e-3, 0.02, 16), (3.2e-9, 0.02, 16),
                                           (3.1e-9, 0.02, 16), (1.6e-10, 0.02, 16), (1e-300, 0.02, 16),
                                           (5e-324, 1.0, 16), (5e-324, 1e300, 2), (3.0, 1e305, 16),
                                           # x = 1e-5, where ln x is off ln tanh x by x**2 / 3.
                                           (1.6e-6, 0.01, 16)):
            with self.subTest(gamma=gamma, temperature=temperature, slices=slices):
                coupling = solvers.trotter_coupling(gamma, temperature, slices)
                self.assertTrue(math.isfinite(coupling))
                self.assertAlmostEqual(coupling / exact(gamma, temperature, slices), 1.0, delta=1e-13)
        self.assertAlmostEqual(solvers.trotter_coupling(5e-324, 1.0, 16), 373.6, places=1)
        self.assertEqual(solvers.trotter_coupling(3.0, 1e306, 16), math.inf)

    def test_sqa_checks_the_problem_before_its_schedule(self):
        """Verification of d1cad33 (SOLR14-06): every sweep's coupling was computed and stored before the
        problem and penalty were checked, so a refused penalty with 10**7 sweeps took a second and 134 MiB.
        The penalty is refused before any field is computed, and the schedule is read one field at a time."""
        problem = P.AssignmentProblem(items=("a",), engines=("x", "y"), cost={("a", "x"): 1.0, ("a", "y"): 2.0})
        with mock.patch.object(solvers, "_fields", side_effect=AssertionError("the schedule ran first")):
            with self.assertRaises(P.ProblemError) as refused:
                solvers.solve_sqa(problem, seed=0, sweeps=10 ** 7, penalty=-1.0)
        self.assertEqual(str(refused.exception), PENALTY_RANGE)
        self.assertIsInstance(solvers._fields(3.0, 1e-3, 10 ** 9), type(x for x in ()))

    def test_qaoa_checks_every_parameter_before_its_qubit_limit(self):
        """Verification of d1cad33 (SOLR14-04, SOLR14-05): QAOA's checks ran after its return for a problem
        past the qubit limit, so that refusal echoed restarts of 0, True or NaN (which JSON cannot hold), and
        max_evals and max_qubits were never checked: None raised TypeError and NaN ran. Every parameter is
        now checked first, whatever the problem's size."""
        problem = P.AssignmentProblem(items=("a", "b"), engines=("x", "y"),
                                      cost={("a", "x"): 1.0, ("a", "y"): 3.0, ("b", "x"): 2.0, ("b", "y"): 5.0})
        base = {"shots": 16, "restarts": 1, "max_evals": 5}
        refused = qaoa.solve_qaoa(problem, seed=0, max_qubits=1, **base)
        self.assertEqual(refused["status"], "refused")
        json.dumps(refused, allow_nan=False)
        counts = "must be a plain int of at least 1"
        cases = [("restarts", value, f"restarts {counts}") for value in (0, True, math.nan, 1.0)]
        cases += [("max_evals", value, f"max_evals {counts}") for value in (0, None, math.nan, 2.5, True)]
        cases += [("max_qubits", value, f"max_qubits {counts}") for value in (0, None, math.nan, 12.0, True)]
        cases += [("depth", 0, "depth must be 1..8 and shots 1..1000000"),
                  ("shots", 0, "depth must be 1..8 and shots 1..1000000"),
                  ("cvar", 2.0, "cvar must be a float in (0, 1]"), ("cvar", math.nan, "cvar must be a float in (0, 1]")]
        for limit in ({"max_qubits": 1}, {}):
            for name, value, message in cases:
                with self.subTest(limit=limit, name=name, value=value):
                    with self.assertRaises(ValueError) as caught:
                        qaoa.solve_qaoa(problem, seed=0, **{**base, **limit, name: value})
                    self.assertEqual(str(caught.exception), message)
        for name in ("max_evals", "max_qubits"):
            with self.subTest(name=name, value=1):
                result = qaoa.solve_qaoa(problem, seed=0, **{**base, name: 1})
                json.dumps(result, allow_nan=False)
                self.assertIn(result["status"], ("refused",) if name == "max_qubits" else ("feasible", "no-feasible-sample"))
                self.assertIs(type(result["params"]["maxEvaluations"]), int)


class FinalReviewScheduleTests(unittest.TestCase):
    """Final review of a50df05."""

    def test_the_cp_sat_seed_is_reduced_to_an_int32(self):
        """Review of the fixes: without OR-Tools the test below cannot reach the seed, so the
        reduction is checked on its own, on every host."""
        for seed, expected in ((None, 0), (0, 0), (5, 5), (2 ** 31 - 1, 2 ** 31 - 1), (2 ** 31, 0),
                               (2 ** 40 + 3, 3), (-1, 2 ** 31 - 1), (-2 ** 31 - 1, 2 ** 31 - 1)):
            with self.subTest(seed=seed):
                self.assertEqual(schedule.cp_sat_seed(seed), expected)
                self.assertTrue(0 <= schedule.cp_sat_seed(seed) < 2 ** 31)

    def test_cp_sat_workers_are_checked(self):
        problem = schedule.random_schedule(1, jobs=4)
        for workers in (0, 257, 2 ** 31, 1.5, True, "2"):
            with self.subTest(workers=workers), self.assertRaisesRegex(schedule.ScheduleError, "workers"):
                schedule.solve_cpsat(problem, workers=workers)

    @unittest.skipUnless(HAS_ORTOOLS, "OR-Tools is optional; without it CP-SAT never reaches the seed")
    def test_cp_sat_takes_any_seed(self):
        """cpsat:F1: CP-SAT's seed is an int32; 2**31 raised TypeError after minutes of benchmarking."""
        problem = schedule.random_schedule(1, jobs=4)
        expected = "optimal"
        reference = schedule.solve_cpsat(problem, seed=0, time_limit=5.0)
        for seed in (2 ** 31 - 1, 2 ** 31, 2 ** 40, -2 ** 31 - 1, 10 ** 30):
            with self.subTest(seed=seed):
                result = schedule.solve_cpsat(problem, seed=seed, time_limit=5.0)
                self.assertEqual((result["status"], result["objective"]), (expected, reference["objective"]))
                self.assertEqual(result["seed"], seed)

    def test_durations_and_starts_are_bounded(self):
        """cpsat:F2: a start or duration past a float's range raised OverflowError in `check`."""
        problem = schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 0),))], {"x": 1})
        for start in (10 ** 309, schedule.MAX_START + 1, -1, 1.0):
            with self.subTest(start=start):
                verdict = schedule.check(problem, {"a": {"engine": "x", "start": start}})
                self.assertFalse(verdict["feasible"])
                self.assertIn("non-negative integer", verdict["violations"][0])
        edge = schedule.check(problem, {"a": {"engine": "x", "start": schedule.MAX_START}})
        self.assertEqual((edge["feasible"], edge["makespan"]), (True, schedule.MAX_START + 1))
        for duration in (10 ** 309, schedule.MAX_DURATION + 1, 0):
            with self.subTest(duration=duration), self.assertRaisesRegex(schedule.ScheduleError, "duration"):
                schedule.ScheduleProblem([schedule.Job("a", duration, (("x", 0),))], {"x": 1})
        longest = schedule.ScheduleProblem([schedule.Job("a", schedule.MAX_DURATION, (("x", 0),))], {"x": 1})
        for solve in (schedule.solve_greedy, schedule.solve_annealing):
            with self.subTest(solver=solve.__name__):
                self.assertEqual(solve(longest)["makespan"], schedule.MAX_DURATION)

    def test_check_judges_an_engine_of_any_type(self):
        """cpsat:F3: an engine given as a list or a dict raised TypeError instead of a violation."""
        problem = schedule.ScheduleProblem([schedule.Job("a", 1, (("x", 0),))], {"x": 1})
        for engine in (["x"], {"x": 1}, None, 3):
            with self.subTest(engine=engine):
                verdict = schedule.check(problem, {"a": {"engine": engine, "start": 0}})
                self.assertEqual(verdict["violations"], [f"a is not authorised for {engine!r}"])

    def test_the_tardiness_term_counts_in_the_cp_sat_bound(self):
        """TS-08: one job of 2**60 with deadline 0 and weight 4 has an objective of 5 * 2**60, past the limit."""
        problem = schedule.ScheduleProblem([schedule.Job("a", 2 ** 60, (("x", 1.0),), deadline=0)], {"x": 1},
                                           tardiness_weight=4.0)
        self.assertEqual(bound_refusal(schedule.solve_cpsat(problem)), ("refused", None, BOUND_REASON))
        lighter = schedule.ScheduleProblem([schedule.Job("a", 2 ** 60, (("x", 1.0),), deadline=0)], {"x": 1},
                                           tardiness_weight=2.0)  # 3 * 2**60 is within the limit
        self.assertEqual(schedule.solve_cpsat(lighter)["status"], "optimal" if HAS_ORTOOLS else "unavailable")

    def test_each_deadline_counts_in_the_cp_sat_bound(self):
        """Review of the fixes (TS-08): the bound multiplies the tardiness term by the number of deadlines.

        Two jobs of 2**59 (horizon 2**60), both due at 0, weight 2: the bound is
        2**60 + 2 * 2**60 * 2 = 5 * 2**60, past the limit. Counting one deadline gives 3 * 2**60.
        """
        jobs = [schedule.Job(name, 2 ** 59, (("x", 1.0),), deadline=0) for name in ("a", "b")]
        problem = schedule.ScheduleProblem(jobs, {"x": 1}, tardiness_weight=2.0)
        self.assertEqual(bound_refusal(schedule.solve_cpsat(problem)), ("refused", None, BOUND_REASON))


if __name__ == "__main__":
    unittest.main()
