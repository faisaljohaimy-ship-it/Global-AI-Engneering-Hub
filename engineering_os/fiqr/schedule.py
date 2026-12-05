"""Q1: scheduling tasks onto engines under hard constraints.

Hard constraints, never traded against the objective:

- eligibility: a job runs only on an engine it is authorised for;
- precedence: a job starts after every dependency has ended;
- capacity: an engine runs at most `capacity[engine]` jobs at once;
- path exclusion: two jobs whose file scopes overlap never run at the same time,
  on any engine;
- budget: the summed cost of the chosen engines stays within `budget`.

The objective is makespan + tardiness_weight * total tardiness + cost_weight * cost.
Times are integers (for example minutes). `check` is the one validator. Every
solver's plan, CP-SAT's included, is judged by it.
"""

import heapq
import math
import pathlib
import random
from dataclasses import dataclass

from engineering_os.fiqr import contract

MAX_JOBS = 256


class ScheduleError(ValueError):
    """A scheduling problem the model refuses."""


@dataclass(frozen=True)
class Job:
    id: str
    duration: int
    engines: tuple  # ((engine, cost), ...)
    deps: tuple = ()
    paths: tuple = ()
    deadline: int = None


def _overlap(left, right):
    for a in left:
        for b in right:
            pa, pb = pathlib.PurePosixPath(a), pathlib.PurePosixPath(b)
            if pa == pb or pa in pb.parents or pb in pa.parents:
                return True
    return False


class ScheduleProblem:
    def __init__(self, jobs, capacity, budget=None, tardiness_weight=1.0, cost_weight=0.0):
        if not jobs or len(jobs) > MAX_JOBS:
            raise ScheduleError(f"a schedule needs 1 to {MAX_JOBS} jobs")
        if not isinstance(capacity, dict) or not capacity:
            raise ScheduleError("capacity maps each engine to its concurrent slots")
        for engine, slots in capacity.items():
            if not isinstance(engine, str) or type(slots) is not int or slots < 1:
                raise ScheduleError("each engine needs at least one slot")
        self.jobs = {}
        for job in jobs:
            if not isinstance(job, Job) or not job.id or job.id in self.jobs:
                raise ScheduleError("jobs need distinct ids")
            if type(job.duration) is not int or job.duration < 1:
                raise ScheduleError(f"{job.id}: duration must be a positive integer")
            if not job.engines:
                raise ScheduleError(f"{job.id}: no authorised engine")
            for engine, cost in job.engines:
                if engine not in capacity:
                    raise ScheduleError(f"{job.id}: unknown engine {engine}")
                if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
                    raise ScheduleError(f"{job.id}: cost must be a finite non-negative number")
            if len({engine for engine, _ in job.engines}) != len(job.engines):
                raise ScheduleError(f"{job.id}: an engine is listed twice")
            if job.deadline is not None and (type(job.deadline) is not int or job.deadline < 0):
                raise ScheduleError(f"{job.id}: deadline must be a non-negative integer")
            self.jobs[job.id] = job
        for job in jobs:
            for dep in job.deps:
                if dep not in self.jobs or dep == job.id:
                    raise ScheduleError(f"{job.id}: unknown dependency {dep}")
        for name, value in (("budget", budget), ("tardiness_weight", tardiness_weight), ("cost_weight", cost_weight)):
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value) or value < 0):
                raise ScheduleError(f"{name} must be a finite non-negative number")
        self.capacity = dict(capacity)
        self.budget = budget
        self.tardiness_weight = float(tardiness_weight)
        self.cost_weight = float(cost_weight)
        self.order = self._topological()
        ids = sorted(self.jobs)
        self.conflicts = {job_id: set() for job_id in ids}
        for index, left in enumerate(ids):
            for right in ids[index + 1:]:
                if _overlap(self.jobs[left].paths, self.jobs[right].paths):
                    self.conflicts[left].add(right)
                    self.conflicts[right].add(left)
        self.tail = self._tails()

    def _topological(self):
        indegree = {job_id: len(job.deps) for job_id, job in self.jobs.items()}
        children = {job_id: [] for job_id in self.jobs}
        for job in self.jobs.values():
            for dep in job.deps:
                children[dep].append(job.id)
        ready = sorted(job_id for job_id, count in indegree.items() if count == 0)
        heapq.heapify(ready)
        order = []
        while ready:
            current = heapq.heappop(ready)
            order.append(current)
            for child in children[current]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    heapq.heappush(ready, child)
        if len(order) != len(self.jobs):
            raise ScheduleError("dependency cycle")
        return order

    def _tails(self):
        """Longest remaining path (own duration included): the critical-path priority."""
        children = {job_id: [] for job_id in self.jobs}
        for job in self.jobs.values():
            for dep in job.deps:
                children[dep].append(job.id)
        tail = {}
        for job_id in reversed(self.order):
            tail[job_id] = self.jobs[job_id].duration + max((tail[c] for c in children[job_id]), default=0)
        return tail

    def cost(self, job_id, engine):
        return dict(self.jobs[job_id].engines)[engine]

    def lower_bound(self):
        """Critical path length: no plan finishes sooner. It ignores capacity and exclusion."""
        return max(self.tail.values())


def check(problem, plan):
    """Judge a plan `{job: {"engine", "start"}}`: `{"feasible", "violations", "objective", "makespan", ...}`."""
    violations = []
    if not isinstance(plan, dict):
        return {"feasible": False, "violations": ["not a plan"], "objective": None}
    unknown = sorted(set(plan) - set(problem.jobs), key=str)
    if unknown:
        violations.append(f"unknown jobs {unknown}")
    rows = {}
    for job_id, job in problem.jobs.items():
        entry = plan.get(job_id)
        if not isinstance(entry, dict) or set(entry) != {"engine", "start"}:
            violations.append(f"{job_id} unscheduled")
            continue
        engine, start = entry["engine"], entry["start"]
        if engine not in dict(job.engines):
            violations.append(f"{job_id} is not authorised for {engine!r}")
            continue
        if type(start) is not int or start < 0:
            violations.append(f"{job_id} start must be a non-negative integer")
            continue
        rows[job_id] = (engine, start, start + job.duration)
    if len(rows) != len(problem.jobs):
        return {"feasible": False, "violations": violations, "objective": None}
    for job_id, job in problem.jobs.items():
        for dep in job.deps:
            if rows[job_id][1] < rows[dep][2]:
                violations.append(f"{job_id} starts before {dep} ends")
    for engine, slots in problem.capacity.items():
        events = []
        for job_id, (chosen, start, end) in rows.items():
            if chosen == engine:
                events += [(start, 1), (end, -1)]
        running = 0
        for _, change in sorted(events, key=lambda event: (event[0], event[1])):
            running += change
            if running > slots:
                violations.append(f"{engine} runs more than {slots} jobs at once")
                break
    for job_id, others in problem.conflicts.items():
        for other in others:
            if job_id < other:
                a, b = rows[job_id], rows[other]
                if a[1] < b[2] and b[1] < a[2]:
                    violations.append(f"{job_id} and {other} share files and overlap in time")
    spend = math.fsum(problem.cost(job_id, rows[job_id][0]) for job_id in rows)
    if problem.budget is not None and spend > problem.budget + 1e-9:
        violations.append(f"cost {spend:.6g} exceeds budget {problem.budget:.6g}")
    makespan = max(end for _, _, end in rows.values())
    tardiness = sum(max(0, rows[j][2] - job.deadline) for j, job in problem.jobs.items() if job.deadline is not None)
    value = makespan + problem.tardiness_weight * tardiness + problem.cost_weight * spend
    return {"feasible": not violations, "violations": violations, "objective": value,
            "makespan": makespan, "tardiness": tardiness, "cost": spend}


def _earliest(problem, job_id, engine, ready, placed):
    """Earliest start at or after `ready` on `engine` that respects capacity and path exclusion."""
    duration = problem.jobs[job_id].duration
    slots = problem.capacity[engine]
    same = [(s, e) for j, (eng, s, e) in placed.items() if eng == engine]
    blocking = [(placed[o][1], placed[o][2]) for o in problem.conflicts[job_id] if o in placed]
    candidates = sorted({ready} | {e for _, e in same if e > ready} | {e for _, e in blocking if e > ready})
    for start in candidates:
        end = start + duration
        if any(s < end and start < e for s, e in blocking):
            continue
        points = sorted({start} | {s for s, _ in same if start <= s < end})
        if all(sum(1 for s, e in same if s <= t < e) < slots for t in points):
            return start
    raise ScheduleError("no start found")  # unreachable: the last end is always free


def decode(problem, priority, engines=None):
    """Serial schedule generation: place jobs in `priority` order once their dependencies are placed.

    `engines` optionally fixes each job's engine; otherwise the engine with the
    earliest end (then lowest cost) that keeps the budget reachable is chosen.
    Returns the plan, or None when the budget cannot be met this way.
    """
    rank = {job_id: index for index, job_id in enumerate(priority)}
    cheapest = {j: min(c for _, c in job.engines) for j, job in problem.jobs.items()}
    placed, plan, spend = {}, {}, 0.0
    waiting = set(problem.jobs)
    while waiting:
        ready_jobs = [j for j in waiting if all(d in placed for d in problem.jobs[j].deps)]
        job_id = min(ready_jobs, key=lambda j: (rank[j], j))
        job = problem.jobs[job_id]
        ready = max((placed[d][2] for d in job.deps), default=0)
        rest = math.fsum(cheapest[j] for j in waiting if j != job_id)
        options = []
        choices = [engines[job_id]] if engines else [engine for engine, _ in job.engines]
        for engine in choices:
            cost = problem.cost(job_id, engine)
            if problem.budget is not None and spend + cost + rest > problem.budget + 1e-9:
                continue
            start = _earliest(problem, job_id, engine, ready, placed)
            options.append((start + job.duration, cost, engine, start))
        if not options:
            return None
        end, cost, engine, start = min(options)
        placed[job_id] = (engine, start, end)
        plan[job_id] = {"engine": engine, "start": start}
        spend += cost
        waiting.remove(job_id)
    return plan


def _answer(name, family, problem, plan, seed, params, details=None):
    verdict = check(problem, plan) if plan is not None else {"feasible": False, "violations": ["no plan"], "objective": None}
    status = ("feasible" if verdict["feasible"] else "infeasible-answer") if plan is not None else "no-plan"
    return {"solver": name, "family": family, "status": status, "plan": plan if verdict["feasible"] else None,
            "objective": verdict["objective"] if verdict["feasible"] else None,
            "makespan": verdict.get("makespan"), "violations": verdict["violations"], "seed": seed,
            "params": params, "details": {"lowerBound": problem.lower_bound(), **(details or {})}}


def solve_greedy(problem, seed=None):
    priority = sorted(problem.jobs, key=lambda j: (-problem.tail[j], j))
    return _answer("critical-path-sgs", "classical-heuristic", problem, decode(problem, priority), seed,
                   {"priority": "longest remaining path"})


def solve_annealing(problem, seed=0, iterations=2000):
    """Simulated annealing over (priority order, engine choice), each state decoded by `decode`."""
    rng = random.Random(seed)
    priority = sorted(problem.jobs, key=lambda j: (-problem.tail[j], j))
    start_plan = decode(problem, priority)
    if start_plan is None:
        return _answer("sgs-annealing", "quantum-inspired", problem, None, seed, {"iterations": iterations})
    engines = {j: start_plan[j]["engine"] for j in problem.jobs}
    current = check(problem, start_plan)["objective"]
    best_plan, best = start_plan, current
    hot = max(1.0, 0.1 * current)
    cold = 0.01
    ids = sorted(problem.jobs)
    accepted = 0
    for step in range(iterations):
        temperature = hot * (cold / hot) ** (step / max(1, iterations - 1))
        trial_priority, trial_engines = list(priority), dict(engines)
        if rng.random() < 0.5 and len(priority) > 1:
            a = rng.randrange(len(priority) - 1)
            trial_priority[a], trial_priority[a + 1] = trial_priority[a + 1], trial_priority[a]
        else:
            job_id = rng.choice(ids)
            trial_engines[job_id] = rng.choice([engine for engine, _ in problem.jobs[job_id].engines])
        plan = decode(problem, trial_priority, trial_engines)
        if plan is None:
            continue
        value = check(problem, plan)["objective"]
        if value <= current or rng.random() < math.exp(-(value - current) / temperature):
            priority, engines, current = trial_priority, trial_engines, value
            accepted += 1
            if value < best - 1e-12:
                best_plan, best = plan, value
    return _answer("sgs-annealing", "quantum-inspired", problem, best_plan, seed,
                   {"iterations": iterations, "hot": hot, "cold": cold},
                   {"acceptance": accepted / iterations if iterations else None})


def solve_cpsat(problem, seed=0, time_limit=10.0, workers=1):
    """CP-SAT with optional intervals per engine. Needs OR-Tools; without it the result is `unavailable`.

    Costs are scaled to integer micro-units for the solver. The returned plan is
    still judged by `check` with the original numbers.
    """
    try:
        from ortools.sat.python import cp_model
    except ImportError:
        return {"solver": "cp-sat", "family": "classical-exact", "status": "unavailable", "plan": None,
                "objective": None, "makespan": None, "violations": [], "seed": seed,
                "params": {"timeLimit": time_limit}, "details": {"reason": "ortools is not installed"}}
    scale = 1_000_000
    model = cp_model.CpModel()
    horizon = sum(job.duration for job in problem.jobs.values())
    start, end, interval, presence, spend_terms = {}, {}, {}, {}, []
    per_engine = {engine: [] for engine in problem.capacity}
    for job_id, job in sorted(problem.jobs.items()):
        start[job_id] = model.new_int_var(0, horizon, f"s_{job_id}")
        end[job_id] = model.new_int_var(0, horizon, f"e_{job_id}")
        interval[job_id] = model.new_interval_var(start[job_id], job.duration, end[job_id], f"i_{job_id}")
        flags = []
        for engine, cost in job.engines:
            flag = model.new_bool_var(f"p_{job_id}_{engine}")
            presence[(job_id, engine)] = flag
            flags.append(flag)
            per_engine[engine].append(model.new_optional_interval_var(
                start[job_id], job.duration, end[job_id], flag, f"o_{job_id}_{engine}"))
            spend_terms.append((round(cost * scale), round(problem.cost_weight * cost * scale), flag))
        model.add_exactly_one(flags)
        for dep in job.deps:
            model.add(start[job_id] >= end[dep])
    for engine, intervals in per_engine.items():
        if intervals:
            model.add_cumulative(intervals, [1] * len(intervals), problem.capacity[engine])
    for job_id, others in problem.conflicts.items():
        for other in others:
            if job_id < other:
                model.add_no_overlap([interval[job_id], interval[other]])
    spend = sum(value * flag for value, _, flag in spend_terms)
    if problem.budget is not None:
        model.add(spend <= math.floor(problem.budget * scale + 1e-6))
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, [end[j] for j in problem.jobs])
    tardiness = []
    for job_id, job in problem.jobs.items():
        if job.deadline is not None:
            late = model.new_int_var(0, horizon, f"t_{job_id}")
            model.add(late >= end[job_id] - job.deadline)
            tardiness.append(late)
    objective = (scale * makespan + round(problem.tardiness_weight * scale) * sum(tardiness)
                 + sum(weighted * flag for _, weighted, flag in spend_terms))
    model.minimize(objective)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_workers = int(workers)
    solver.parameters.random_seed = int(seed or 0)
    status = solver.solve(model)
    name = solver.status_name(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"solver": "cp-sat", "family": "classical-exact", "status": "infeasible" if status == cp_model.INFEASIBLE else name.lower(),
                "plan": None, "objective": None, "makespan": None, "violations": [], "seed": seed,
                "params": {"timeLimit": time_limit, "workers": workers}, "details": {"solverStatus": name}}
    plan = {}
    for job_id, job in problem.jobs.items():
        engine = next(e for e, _ in job.engines if solver.boolean_value(presence[(job_id, e)]))
        plan[job_id] = {"engine": engine, "start": int(solver.value(start[job_id]))}
    result = _answer("cp-sat", "classical-exact", problem, plan, seed, {"timeLimit": time_limit, "workers": workers},
                     {"solverStatus": name, "provedOptimal": status == cp_model.OPTIMAL})
    if result["status"] == "feasible" and status == cp_model.OPTIMAL:
        result["status"] = "optimal"
    return result


SOLVERS = {"critical-path-sgs": solve_greedy, "sgs-annealing": solve_annealing, "cp-sat": solve_cpsat}


def from_tasks(records, capacity, unit_ms=60_000, budget=None):
    """Build a schedule from F1QuantumTasks: duration is maxRuntimeMs in `unit_ms` units (rounded up),
    the only authorised engine is the task's engine, the cost is maxCostUsd, and overlapping file scopes
    in one repository exclude each other. Terminal tasks are left out; a dependency on one is met."""
    graph = contract.validate_graph(records)
    tasks = {task["taskId"]: task for task in (contract.validate_task(r) for r in records)}
    live = {task_id for task_id, task in tasks.items() if task["state"] not in contract.TERMINAL}
    unmet = sorted(task_id for task_id, task in tasks.items() if task["state"] in ("failed", "cancelled"))
    jobs = []
    for task_id in graph["order"]:
        if task_id not in live:
            continue
        task = tasks[task_id]
        blocked = [dep for dep in task["dependencies"] if dep in unmet]
        if blocked:
            raise ScheduleError(f"{task_id} depends on {blocked}, which will not complete")
        paths = tuple(f"{task['repository'].lower()}::{path}" for path in task["allowedPaths"])
        jobs.append(Job(id=task_id, duration=-(-task["maxRuntimeMs"] // unit_ms),
                        engines=((task["engine"], float(task["maxCostUsd"])),),
                        deps=tuple(dep for dep in task["dependencies"] if dep in live), paths=paths))
    if not jobs:
        raise ScheduleError("no live task to schedule")
    return ScheduleProblem(jobs, capacity, budget=budget)


def random_schedule(seed, jobs=12, engines=2, slots=2, density=0.2, shared_paths=4, budget_ratio=None):
    """A seeded synthetic scheduling instance for tests and the benchmark lab."""
    rng = random.Random(seed)
    names = [f"j{index:02d}" for index in range(jobs)]
    engine_names = [f"e{index}" for index in range(engines)]
    rows = []
    for index, name in enumerate(names):
        allowed = [e for e in engine_names if rng.random() < 0.8] or [rng.choice(engine_names)]
        deps = tuple(other for other in names[:index] if rng.random() < density / max(1, index) * 3)
        paths = (f"src/p{rng.randrange(shared_paths)}",) if rng.random() < 0.5 else (f"src/own{index}",)
        deadline = rng.randrange(5, 40) if rng.random() < 0.3 else None
        rows.append(Job(id=name, duration=rng.randint(1, 9), engines=tuple((e, round(rng.uniform(0.05, 1.0), 3)) for e in allowed),
                        deps=deps, paths=paths, deadline=deadline))
    capacity = {e: slots for e in engine_names}
    budget = None
    if budget_ratio is not None:
        budget = round(sum(min(c for _, c in job.engines) for job in rows) * budget_ratio, 3)
    return ScheduleProblem(rows, capacity, budget=budget)
