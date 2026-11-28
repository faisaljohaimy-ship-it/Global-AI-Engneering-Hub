# L03 — Agent-team policy

Status: policy `governance/policies/agent-team.json` (version 2.1.0), loader
`engineering_os/agent_team.py`, tests `tests/test_agent_team.py`, evidence
`docs/evidence/gaie-20-layers/agent-team-concurrency.json`. Read today by
`engineering_os/orchestrator.py`, the router's team block (`engineering_os/gaie_router.py`),
`engineering_os/build_engine.py` and `engineering_os/upgrade_engine.py`. Team D role
`adaptive-agent-orchestration-engineer`. A team in this policy is a staffing plan. Nothing
here starts an agent or calls a model; `admit` only reads three host facts.

## 1. The rule

Every build and every upgrade is staffed by the standing team: the twenty specialist roles
of `governance/agent-roles.json`, working in parallel within the security and resource
policy. The policy says four things:

* **Who.** The roster of the intents `build` and `upgrade` is all twenty roles, in registry
  order. A role with no work in a given plan is listed as omitted with a reason. It is never
  dropped silently. A team never has more than 20 roles.
* **How many at once.** The roster is not the number of agents running at the same moment.
  Each agent is admitted by its work class (section 2).
* **Who checks.** The reviewer of a work item is never its producer. The registry's reviewer
  role (`independent-assurance-engineer`) is mandatory in every roster.
* **Automatically.** Every build and upgrade route plan carries the team block: roles,
  omitted roles, each staffed role's reviewer, the policy version and digest, the work-class
  rules and the `admit` command. Every build plan (`plan`, `plan-app`) and every upgrade plan,
  audit and upgrade report carries the full team record (section 9). No owner step is needed
  to apply the policy.

The intents `audit`, `accelerate`, `repair`, `cinematic` and `release` have no standing
roster. Audit is a read-only review by the `gaie-verifier` agent and release is gated by a
separate owner approval. The three scoped passes keep the router's workstream sizing (at most
20) until the owner adds a roster for them. Their agents are admitted by work class all the
same.

## 2. Admission by work class

Version 1.0.0 had one CPU-based number, `effective = min(20, CPUs × 2)`, for every agent.
Version 2.0.0 replaced it with admission by work class. Version 2.1.0 fails closed where 2.0.0
did not (an independent review of 2026-11-28):

| Class | Work | At most at once | Gates |
|---|---|---|---|
| `lean` | reading, reviewing, editing, targeted tests run one at a time | `session_limit` (20) | MemAvailable ≥ 1024 MiB |
| `heavy` | full local suites, builds with browsers, renders | `min(20, agents_per_cpu × CPUs)` (8 on 4 CPUs) | 1-minute load < 1.5 × CPUs (6.0 on 4 CPUs); MemAvailable ≥ 2048 MiB |

* Both classes together never exceed `session_limit` (20) or the runner's own limit. Inside
  the workflow runner that is `min(16, CPUs − 2)`, which is 2 on 4 CPUs.
* A task is `heavy` when its acceptance or commands run a full suite, a build with browsers
  or a render. The policy lists the phrases (`classes.heavy.markers`, for example
  `unittest discover`, `make test`, `cargo test`, `go test`, `npm run test`, `vite build`,
  `playwright`, `puppeteer`, `render`) and the suite runners (`classes.heavy.suite_runners`:
  `unittest`, `pytest`). A suite runner is heavy unless every word it gets is an option, an
  option's value, a shell redirection or a test target (a `test_*` / `*_test` module or id,
  or a `test_*.py` / `*_test.py` file with optional `::` node ids), and at least one is a
  target: `python3 -m unittest tests.test_agent_team` and `pytest -k x tests/test_router.py::test_x`
  are lean; `python3 -m unittest -v`, `pytest -q`, `pytest tests/ tests/test_a.py`,
  `pytest -c pytest.ini` and `python3 -m unittest tests.unit` are heavy (team-seams RT-1). A task with no acceptance, no commands and no declared class is `heavy` too: its
  work is unknown, so it is admitted as the heavier class. Otherwise it is `lean`. A declared
  class can raise lean to heavy, never lower heavy to lean.
* Memory is MemAvailable from `/proc/meminfo`. Where that file is absent, `admit` reads free
  physical pages from `os.sysconf` (`SC_AVPHYS_PAGES × SC_PAGE_SIZE`), a lower bound of
  MemAvailable, so the gate can only err closed. macOS and Windows have neither.
* A gate whose fact cannot be measured stays closed. Without a load average no heavy agent
  starts. Without either memory source `admit` refuses every class with `memory unknown`. The
  Team step of both skills then starts no agent, does the work items one at a time in the lead
  session and reports that limitation.
* **Quota rule.** On any model rate-limit or usage-limit signal (HTTP 429, "You've hit your
  ... limit"): stop launching agents of every class, let the running agents finish, and after
  the reset resume at half the concurrency that was running at the signal, at least 1. A
  further signal halves again: 19 → 9 → 4 → 2 → 1.
* Never start a model-backed agent to test concurrency. Concurrency is measured from host
  facts and from agents that already run for real work.

The orchestrator's development lanes run full suites, so their wave cap (`effective` in
`orchestrator.host_cap` and in `agent_team show`) is the heavy cap. Their tasks carry no
acceptance text, so `plan_waves` admits them as heavy. Its first wave uses
`min(start, effective)`, which is 4 on 4 CPUs.

### Measured facts

Observed by the orchestrator in this recovery run (source `orchestrator-observed-2026-11-28`;
the policy records each with its UTC time in `concurrency.observed`):

* Host: 4 CPUs, 15 GiB RAM. The Claude Code Agent tool accepted up to 20 concurrent
  background agents. The workflow runner allowed only `min(16, CPUs − 2)` = 2 at once.
* 08:16Z–08:36Z: 19 agents (scouts, reviewers, implementers) ran concurrently. At 08:36Z all
  of them stopped at once on a model usage limit (HTTP 429). The binding constraint was the
  subscription's model quota, not CPU or memory.
* 08:57Z: 18 agents were launched in one batch and ran concurrently. Over the following three
  hours 15 to 19 agents ran at a time with no fork EAGAIN and no memory failure.
* 1-minute load average: 1.76 at 08:37Z; 1.79 at 11:50Z with 11 agents running. Lean agents
  spend most of their time waiting on model calls. CPU load comes from the tests they run.

Earlier evidence in the tree:

* `swarm/phase3/evidence/team.json`: 20 development lanes at once, none met a limit, the
  joined suite passed.
* `swarm/phase3/evidence/team2.json` and ECONOMICS.md: 16 lanes at once running full local
  suites; the suite did not pass and verified tasks per million tokens fell from 4.97 to
  2.23, so the recommender shrank to 8.
* `docs/evidence/gaie-20-layers/scenario-h.json`: 11 agents at once running full suites hit
  fork EAGAIN, BlockingIOError and timeouts at load averages from 8.5 to 29 on 4 CPUs.

`python3 scripts/agent_team_concurrency.py record` writes one snapshot of this host (CPU
count, 1-minute load, MemAvailable) and its UTC time to
`docs/evidence/gaie-20-layers/agent-team-concurrency.json`, with what `admit` allows on that
snapshot. The command is re-run after every policy or loader change, so the snapshot moves
with the shared host's load. CI recomputes what follows from the recorded facts; it cannot
re-measure the facts themselves (section 7).

| Number | Value | Kind | Evidence |
|---|---|---|---|
| session_limit (lean limit) | 20 | measured, observed | `swarm/evidence/host-limits.json` agent_tool peak 20; `swarm/phase2/README.md` finding 2 (the host refused calls past the twentieth); `swarm/phase3/evidence/team.json`; observation `agent-tool-20`; observation `batch-18` (no fork or memory failure at 15–19) |
| agents_per_cpu (heavy cap) | 2 | policy | `scenario-h.json` host_cap_policy (cap 8 on 4 CPUs); fork EAGAIN at 11 (host_pressure); `team2.json` 16 at once, suite not passing; ECONOMICS.md 4.97 to 2.23, shrink to 8 |
| start | 4 | policy | scenario-h.json next_wave limits and the simulated first wave |
| workflow runner | min(16, CPUs − 2) | documented, observed | `swarm/evidence/host-limits.json` workflow_tool; observation `agent-tool-20` |
| load gate | 1.5 × CPUs | policy | below the lowest failing load in scenario-h.json (8.5 on 4 CPUs, also ~29); above the observed 1.76 and 1.79 |
| memory floors | 1024 / 2048 MiB | policy | a 15.7 GB host (`host-limits.json`); no memory failure at 19 agents (observation `batch-18`). Not a measured per-agent footprint |
| quota back-off | stop, then ÷ 2, at least 1 | observed, documented | observation `quota-stop-19`; ECONOMICS.md "Any limit error in the last wave: stop." and "halve the agents (to at least 1)" |

Twenty agents at once is the Agent tool's accepted maximum and the policy's session limit. It
is not a measured throughput optimum. The binding limit at 19 agents was the model quota.

## 3. Waves

`orchestrator.plan` orders the work in dependency waves: team A first, teams B to F in
parallel, then G, then H. For the twenty-role goal the dependency waves are [3, 13, 2, 2].
Its lanes are heavy, so on 4 CPUs `plan_waves` splits the 13 lanes of B to F at the heavy cap
and returns [3, 8, 5, 2, 2].

`plan_waves(tasks, host)` gives each task its work class and puts the tasks in waves that
`admit` allows, in dependency order. A wave holds at most 20 agents, of which at most the
heavy cap run heavy work, one task per agent. A ready set larger than that runs as successive
waves. For example, on 4 CPUs:

* 12 heavy and 10 lean ready tasks run as 8 heavy + 10 lean, then 4 heavy;
* 25 lean tasks run as 20, then 5;
* with a 1-minute load of 7.0 the lean tasks run and the heavy tasks are returned as blocked
  with the load-gate reason;
* during a quota stop nothing is admitted; after resuming from 19, 12 lean tasks run 9 + 3.

The host facts in a wave plan are one snapshot. `admit` runs again on the live host before
each launch. `orchestrator.schedule` sizes the next wave of development lanes with
`economics.recommend_concurrency`:

* stop on a limit error;
* halve on any conflict;
* grow only when verified tasks per million tokens improved;
* never go above `effective` (the heavy cap).

## 4. Omitted with a reason

`check_staffing(plan, intent)` accounts for every one of the twenty roles as staffed or
omitted. A planner can give its own reason with
`"omitted": [{"role", "reason"}]`. Otherwise the reason is one of these:

* the role reviews work items as an independent reviewer or approval-panel member;
* no work item in this plan is assigned to it;
* it is not in the intent's roster.

The check refuses all of the following:

* more agents than the session limit;
* an unknown role;
* a role outside the roster;
* a reviewer that produced its own item;
* a mandatory role that neither works nor reviews;
* a policy whose role list differs from the registry.

For example, the spec build of `tests/fixtures/upgrade/taskapp/gaie-spec.json` has 5 roles
staffed and 15 omitted, each with a reason.

## 5. How the owner changes it

The policy lives in one file, `governance/policies/agent-team.json`. To change it:

1. Edit the file. For example, trim a roster, lower `session_limit`, change `agents_per_cpu`,
   `start`, the load gate, a memory floor, the heavy phrases or suite runners, or add a
   roster for another intent.
2. Raise `policy_version`. Use a minor step for a number and a major step for a roster or
   rule change.
3. Run `python3 -m unittest tests.test_agent_team`. It must pass.

The test pins these points:

* The role list equals the registry.
* Every number equals the evidence it cites. A new number needs a new evidence entry: a file
  (`file`, JSON `pointer`, `value`, or `contains` for text) or an orchestrator observation
  (`observation`, `key`, `value`, or `contains` for its fact). An observation records its
  source, its UTC time or interval, the fact in words and its numbers.
* `docs/evidence/gaie-20-layers/agent-team-concurrency.json` is bound to the policy: after an
  edit, run `python3 scripts/agent_team_concurrency.py record`.
* The orchestrator's constants and the router's `max_agents` agree with the policy.
* The full build and upgrade rosters are an owner decision of 2026-11-28. A later decision
  that trims a roster changes the policy and the one assertion in
  `PolicyTests.test_build_and_upgrade_staff_all_twenty` in the same commit.

The loader refuses:

* duplicate JSON keys;
* unknown fields;
* a `session_limit` above 20 (the measured host limit; the policy can lower it, never raise
  it);
* a roster above `session_limit`;
* a roster without the reviewer role;
* a work class other than `lean` and `heavy`, a heavy class without the load gate, a class
  without the memory gate, a heavy floor below the lean floor, a quota divisor below 2;
* a measurement rule that does not forbid starting model-backed agents to test concurrency.

## 6. Commands

```
python3 -m engineering_os.agent_team show [--intent build|upgrade] [--cpus N] [--runner agent|workflow] [--json]
python3 -m engineering_os.agent_team check PLAN.json --intent build [--json]
python3 -m engineering_os.agent_team role ROLE_ID [--json]
python3 -m engineering_os.agent_team evidence
python3 -m engineering_os.agent_team admit --class lean|heavy [--running N] [--running-heavy M]
    [--runner agent|workflow] [--quota-stopped | --resume-from N] [--json]
python3 scripts/agent_team_concurrency.py record | check
```

`admit` exits 0 when one more agent of the class may start now, 1 when a limit or a gate
refuses it, and 2 on bad input (an unknown class, a negative count), with a JSON refusal
under `--json`. `--running N` counts every running agent; for a heavy admission all of them
count as heavy unless `--running-heavy M` says how many are. After a quota signal run it with
`--quota-stopped` (refuses everything), and after the reset with `--resume-from N`, where N
agents ran at the signal. N is 0 to the runner's total limit (`session_limit`, or the
workflow runner's `min(16, CPUs − 2)` when it is lower): no session or runner runs more, so a
larger N is bad input (exit 2), never a way back to the full limit (team-seams RT-2). A route plan names the command for its own install in
`agents.concurrency.admit`.

The skills `gaie-build` (step 3) and `gaie-upgrade` (step 4) carry one Team step: staff
`agents.team`, record omitted roles with a reason, start each staffed role as a
`gaie-specialist` agent and, after it, the reviewer `agents.reviewers` names for it, run
`admit` before every start, stop on a
quota signal and resume with `--resume-from`. On a `memory unknown` refusal they start no
agent and work through the items one at a time in the lead session.

`agents/gaie-specialist.md` (mirrored in `.claude/agents/`) is the definition for one team
member. It works like this:

* It takes a role id and one work item.
* It loads the role's owned paths, default grant and reviewer with `agent_team role`.
* It writes only inside the work item's paths.
* It cannot start agents.
* It hands its result to the reviewer.

Agent definitions load at session start, so a new definition is available only in a new
session (`swarm/evidence/host-limits.json` agent_definitions).

## 7. Declared versus enforced

The policy's `declared_vs_enforced` section lists both halves, and the test checks that every
named test exists.

CI enforces the policy and the plan records. These rules are enforced:

* the schema and its bounds, including the work classes, gates and quota rule;
* the role list equals the registry;
* every number equals the file or the orchestrator observation it cites;
* `admit`: lean up to 20, heavy up to agents_per_cpu × CPUs below the load gate, memory
  floors, quota stop and halving, never above 20 or the runner's limit, bad input refused;
* `plan_waves`: classes from the acceptance, waves within `admit`, dependency order;
* the orchestrator and router limits come from the policy;
* every build and upgrade route plan carries the team block, with each staffed role's
  reviewer; a route with more than 20 roles or an unknown role is refused;
* every build plan and upgrade plan, audit and upgrade report carries a team record valid
  against the policy; a record with more than 20 roles or an unknown role is refused, a record
  whose staffed or omitted role is not a role id is refused, and each reviewer in a record
  must be the one the review rule names;
* the two skills carry the Team step, and their `.claude` mirrors are identical;
* staffing refuses an oversized team or an unknown role and lists omitted roles with reasons;
* the reviewer is never the producer;
* the specialist definition and its mirror are identical and have no Agent tool;
* the concurrency evidence is bound to its sources, and its derived figures are recomputed
  from the host facts it records.

A live session's actual spawning remains declared. These claims are declared only:

* **The team really starts.** A live session decides which agents it starts. No code in this
  repository starts an agent.
* **Role identity.** An agent is the role it claims only by assertion. No identity provider
  authenticates roles.
* **Live concurrency and honest classes.** A session-level count guard needs a PreToolUse hook
  in `.claude/settings.json`. That file is frozen (`swarm/phase3/FREEZE.json`), so no hook can
  count the agents of a session or read their class. The skills tell the lead to run `admit`
  before each start. The host itself refuses agent calls past the twentieth.
* **Quota back-off.** The host reports a usage limit to the session as an error message. No
  code here sees it. The lead passes `--quota-stopped`, then `--resume-from N`.
* **Memory floors.** They are policy floors. No per-agent memory footprint was measured.
* **Recorded host facts.** The CPU count, load and MemAvailable in
  `agent-team-concurrency.json` are as the record command measured them on the host that ran
  it. CI cannot re-measure a past snapshot, so a file with invented facts and the same label
  would pass its check.
* **Writes stay in scope.** The specialist is instructed to write only inside its paths. No
  hook confines it (ORCHESTRATION.md section 9).
* **Other projects.** Sessions in other projects follow the policy only once the bootstrap
  and the pack ship it with the router.

## 8. Cost

Scenario H measured 2,912,758 tokens for 8 agents, which is 416,108 tokens per merged task
(`docs/evidence/gaie-20-layers/scenario-h.json` results.tokens). Twenty work items at that
rate would be about 8.3 million tokens. That figure is arithmetic, not a measurement.

The swarm measured where a worker's cost comes from (`swarm/phase2/README.md` finding 1):

| Worker | First request (tokens) | Input tokens for the same small task |
|---|---|---|
| General worker | 123,865 | 470,079 |
| Lean definition | 5,486 | 50,292 |

This is why the specialist definition is kept short and why omitted roles start no agent. No
tool reported the subscription allowance, and no money figure is derived here.

## 9. Wiring status

These parts read the policy today (`consumers` in the policy; the test checks that each file
uses the loader):

* `engineering_os/orchestrator.py`: session limit, agents per CPU and start;
* `engineering_os/gaie_router.py`: the team block of every build and upgrade route (team,
  omitted roles, each staffed role's reviewer, policy version and digest, the work-class
  rules and the `admit` command; it is not the full team record the engines carry),
  the work-class rules of every other route, and `_enforce`, which refuses a team above the
  maximum, an unknown role or a lean limit above the maximum;
* `engineering_os/build_engine.py`: `team` in every `plan` and `plan-app` result;
* `engineering_os/upgrade_engine.py`: `team` in the plan stage and in the audit and upgrade
  reports (including `report.json` in the run directory).

The team record holds policy numbers only, so plans stay deterministic. It looks like this
(abridged):

```
{"intent": "build", "status": "staffed", "roles": [20 role ids], "omitted": [],
 "reviewers": {"master-build-engine-engineer": "independent-assurance-engineer", ...},
 "policy_version": "2.1.0", "policy_sha256": "...",
 "concurrency": {"lean": {"limit": 20, ...}, "heavy": {"limit": "min(20, 2 x cpus)", ...}, "quota": {...}},
 "spawn": {"agent_type": "gaie-specialist", "admit": "python3 -m engineering_os.agent_team admit ..."}}
```

An intent without a roster gets `status: no-roster`, no roles, and all twenty roles omitted
with the policy's reason.

Also wired: the AGENTS.md rule, the gaie-master-router, gaie-build and gaie-upgrade skills,
the master prompts, `hub.py team`, and shipping of the policy, the loader, the registry and
the specialist through `catalog/packs.json`.

Wired by the team-seams lane (the requests this section used to list):

* AGENTS.md, the gaie-master-router skill and both master prompts (re-pinned 1.3.0) say: start
  each agent only when `agent_team admit` allows its work class, heavy up to `effective` (the
  heavy cap), all classes up to the session limit; they no longer say "waves no larger than
  `effective`".
* the L03 layer record lists `admit`, `plan_waves`, `team_record` and `check_team_record`
  beside `load_policy`, `team_for` and `check_staffing`, and binds `tests/test_agent_team.py`
  and `tests/test_team_seams_agent_team.py`; the orchestration role in
  `governance/agent-roles.json` owns the evidence script, its evidence file and that test file
  (the scenario-h plan digest is refreshed with them);
* `docs/evidence/gaie-20-layers/scenario-i.json`, which binds the policy, the loader, the router
  and the skills, is re-recorded with its own command after these changes.
