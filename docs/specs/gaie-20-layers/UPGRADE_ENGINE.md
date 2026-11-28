# L16 (with L06 and L17) — Master Upgrade Engine

Status: implemented on `gaie/w2-upgrade`. Code: `engineering_os/upgrade_engine.py`.
Acceptance: Scenario B, `tests/test_upgrade_engine.py`. Fixture (the "existing system"):
`tests/fixtures/upgrade/taskapp`. Prompt: the "Engine" section of `prompts/MASTER_UPGRADE.md`.

The engine upgrades an **existing** system. It never builds from scratch and never edits the
target in place: every change is made in a copy inside `workdir`, proved step by step with the
target's own tests and data checksums, and delivered as an upgraded copy, a patch and a
verified rollback. It reuses the hub's engines instead of duplicating them.

| Reused engine | Used for |
|---|---|
| `gaie_router.route` / `classify` | Arabic or English command → intent (upgrade, accelerate, repair, audit), scope, focus; release, build and media are refused |
| `gaie_inventory.inventory` | component map and the coverage matrix (L06) |
| `detectors.run_all`, `detectors.Sandbox` | defects (static; runtime ones on a disposable copy when `healing.json` declares an app) and every sandboxed test run |
| `healing.heal`, `healing.safe_destination`, `healing.apply_patch`, `healing._snapshot` | the `code` step (L17), the only write path, patch verification, tree snapshots |
| `requirements.validate_spec` / `parse(base=)` / `diff_specs` / `acceptance_checks` | the system's spec, the requested change, refused breaking changes, generated acceptance tests |
| `reasoning.decompose` / `trade_off` / `validate_decision` | ordered plan, index choice, final accept/reject |
| `memory.MemoryStore` | stage checkpoints (`task_progress`), the ADR, a sealed checkpoint file |
| `economics.Tokens` / `Money` / `Seconds` | typed usage (zero tokens and money; measured seconds) |

## 1. Public API

| Callable | Side effects | Purpose |
|---|---|---|
| `upgrade(target, *, command, workdir, now=None, tests=None, policy=None, extra_steps=None, environ=None)` | `workspace-write` (a new `workdir/upgrade-*` run directory); none in audit mode | The pipeline below; returns the report. |
| `route_command(command, *, environ=None, workspace=None)` | none | Router decision plus the engine's refusals; `mode`, `scope`, `focus`, `areas`. |
| `requested_changes(command, spec, names=())` | none | Requirements diff of the command against the spec: `ok`, `refused-breaking`, `unmet` additions, or not settled (`UNSETTLED`): `unparsed`, `open-questions`, `unsettled`. Every word is accounted for (`_account`): the router's own vocabulary, function words, the target's name (spec title and slug, project, manifest name, directory), a requirements-lexicon phrase the diff is computed from, or an engine request (`ENGINE_REQUESTS`: unused assets, dead code, slow queries). Wording nothing accounts for, a remove verb used as a command or a negation the diff does not reflect, and a later change verb on a spec item with an empty diff are `unsettled`; `unmet` names the words. `requests` lists the engine requests. |
| `data_manifest(path, columns=None, staging=None)` / `data_preserved(before, after_path, staging=None)` | none on the file (read-only, `immutable=1`); with `staging`, a private snapshot there | Per-table row count and SHA-256 over the original columns; problems list. A database with a `-wal`/`-journal` companion is read through `snapshot_database` in `staging`; without it (audit) only the main file is read, `complete` is false and `data_preserved` reports the data as unproven. |
| `snapshot_database(path, dest, staging)` | writes `dest` and a private `staging` directory it creates | Consistent single-file copy. SQLite never opens the source directory and never sees a journal the engine did not create: the `-journal` is read as bytes first and the copy is refused (`UpgradeError`, before any open) when the journal is hot (an interrupted write transaction) or ends in a super-journal record, because rolling it back would make SQLite delete the file that record names; an empty or zeroed journal (`TRUNCATE`/`PERSIST` residue) holds nothing and is never copied. The main file and a `-wal` whose header and header checksum verify are byte-copied into `staging`; with a `-wal` the copy is opened there and the committed frames are applied, otherwise it is opened `immutable=1`; the copy is refused before anything is written when the database declares more pages than its file and `-wal` hold (`page_count × page_size` above their size plus one page: one valid commit frame can declare billions of pages, which the backup would write as zeros); then the sqlite3 backup API. `dest` keeps the journal mode; `UpgradeError` unless `PRAGMA integrity_check` is `ok` and every table's row count matches the source. |
| `classify_migration(sql)` / `split_sql(sql)` | none | Statement verdicts; raises `UpgradeError` on any statement that can lose or rewrite data. |
| `migrate_database(path, up, down, scratch)` | scratch copies only | Applies `up` to a `snapshot_database` copy, proves data preservation and that `down` restores the schema; returns the migrated bytes as one complete file (the upgrade removes the copy's stale `-wal`/`-shm`/`-journal` when it writes them; the rollback restores them). |
| `asset_references(root, rel, files)` | none | Static proof of use or non-use of one asset. |
| `audit_html`, `fix_html`, `audit_queries`, `audit_validation` | none | The audit checks and the template fixer (deterministic). |
| `verify_receipts(receipts)` | none | Recomputes every receipt hash and chain link. |
| `engine(action, payload, ctx)`, `health()`, `ENGINE_ACTIONS` | see actions | Control-plane contract: `audit` (`none`) and `upgrade` (`workspace-write`). |

`UpgradeError` is raised for every refusal; the target is never changed.

`tests` is `{"start", "pattern"}` (unittest discovery inside the target); otherwise the
manifest's `tests`, otherwise `tests/test*.py`. The optional manifest `gaie-upgrade.json`:

```json
{"schema_version": 1, "name": "task-manager",
 "tests": {"start": "tests", "pattern": "case_*.py"}, "spec": "gaie-spec.json",
 "app": {"module": "app", "routes_variable": "ROUTES", "dispatch": "dispatch",
         "connection": {"module": "store", "connect": "connect", "init": "init", "memory": ":memory:"}},
 "schema": ["schema.sql"], "databases": ["data/tasks.db"], "templates": ["templates"], "assets": ["static"]}
```

Without it, SQLite files are found by their header, schemas by `CREATE TABLE`, templates by
`.html`, assets by extension; the input-validation generator then has no app convention and
reports itself not applicable.

## 2. Pipeline

```
ROUTE → BASELINE → AUDIT → PLAN → APPLY (one receipt per step) → REGRESSION → REPORT
```

1. **ROUTE** (before anything is created) — `route_command`: `release`/deploy (also inside a
   multi-operation command), `build`, the `cinematic` media scope, all-projects runs,
   production words (`production`, «الإنتاج»), unroutable or ambiguous commands are refused,
   and so are questions and commands that mix an operation with read-only or no-change
   wording (the router returns a clarification without an intent). A command that names one
   registered project must be run on that project's verified isolated worktree: for an
   upgrade the router's `workspace_matches` (a clean, private linked worktree of the
   registered repository on a `codex/` or `claude/` branch), for an audit the same
   `workspace_policy.validate_workspace` identity check without the cleanliness rule. Several
   named projects are refused for one target. Otherwise the target is an explicit local
   path; when it lies in a Git checkout, its remotes (`git remote -v`, the hardened Git of
   `workspace_policy`) must not name a registered project unless it is that project's verified
   worktree. Before that Git runs, a `.git` entry on the way to the repository, or a first file
   Git opens of it (`HEAD`, `commondir`, `config`, `config.worktree`, in the Git directory and
   in its common directory), that is not a regular file is refused (`UpgradeError`), and Git
   that gives no answer within its 10 s timeout is refused too (recheck-upgrade-3 N4: a FIFO at
   `.git/config` or `.git/HEAD` made Git block and `subprocess.TimeoutExpired` escape
   `upgrade` after 10 s). The route is a plan and never a write grant; the engine writes only under the
   caller's `workdir`. Policy refusals:
   `network`, `deploy`, any `environment` other than `isolated-copy`, unknown fields.
   `workdir` must be outside the target and outside every Git repository. A requested change
   that `diff_specs` marks breaking is refused here, and so is one that is not settled
   (`unparsed`, `open-questions`, `unsettled`, in Arabic and English): the run stops before
   anything is copied and names what was asked.
2. **BASELINE** — snapshot the target (SHA-256 per file), copy it to
   `workdir/upgrade-*/upgraded`, run the suite twice in disposable copies (disagreeing tests
   are `flaky` and excluded), record every passing test id, the logical manifest of every
   SQLite file read from a verified snapshot of the copy, so committed `-wal` frames count
   (tables, rows, SHA-256 over all columns, indexes, `user_version`,
   `quick_check`), the SHA-256 of every asset, every top-level function/class/method and every
   route. No passing baseline test → `blocked`, nothing is changed.
3. **AUDIT** — `gaie_inventory.inventory`, `detectors.run_all`, and the upgrade checks:
   write routes of a spec entity without a 4xx rejection path, templates without
   `lang`/`dir`, viewport or labels, filtered SQL literals whose `EXPLAIN QUERY PLAN` is a full
   `SCAN`, assets with no internal reference, and the requested change (`requested_changes`).
   The target's schema SQL is data: it runs only in a throwaway `:memory:` database
   (`detectors.schema_memory`) held by a loader process of its own (`detectors.SCHEMA_LOADER`,
   started as `python -I -S -B`, no core file, no file writes): every statement of a target
   script, and every statement the engine runs on the returned connection, runs there and never
   in the engine process. Its authorizer denies `ATTACH` and `VACUUM` (`VACUUM INTO`
   writes a file), `DETACH`, `load_extension` and every `PRAGMA` except schema introspection,
   `foreign_keys` and `user_version`; the attached-database limit is 0 and extension loading
   is off. A script runs one statement at a time; the fts3/fts4/fts5/rtree/geopoly modules may
   prepare their own read-only `PRAGMA 'main'.page_size` / `data_version` (no value, only while
   a statement that uses one of their tables is running), so such schemas load and their
   queries are measured; the script itself still cannot state those pragmas (the one residual:
   the read-only `pragma_page_size('main')` function inside a statement that also uses such a
   table, which touches no file). Memory and time are bounded: one string, blob or row at most 1 MB
   (`SQLITE_LIMIT_LENGTH`), one statement at most 1 MB (`SQLITE_LIMIT_SQL_LENGTH`), one `LIKE` or
   `GLOB` pattern at most 1,000 bytes (`SQLITE_LIMIT_LIKE_PATTERN_LENGTH`; a match runs inside one
   opcode, about 1 second at that bound, and a longer pattern is `size limit`), the main
   and temp databases 4096 pages each (temp kept in memory), and each script 20 million
   instructions, 5 seconds and 64 MiB of resident growth of the loader process, measured
   (`/proc/self/statm`) by the progress handler every 100 instructions and again, with the work
   and the time, after every statement (one of fewer than 100 instructions never reaches the
   handler: recheck-upgrade-4 R1, where 30 such statements of a 0.5 s `LIKE` each, or one 82-byte
   `LIKE` of a 30,000-byte pattern, loaded after 15 to 60 seconds with no refusal). All scripts
   of one load share 20 seconds (`detectors.SQL_SCRIPTS_TIME_S`); the scripts after that are
   reported not loaded (`time limit`), so k schema files never multiply the bound. The loader keeps no
   statement cache, so a prepared statement is freed when its cursor closes (with Python's
   128-entry cache, 50 statements of a 0.9 MB schema of nested views held 1.4 GB, and so did 50
   SQL literals of a `.py` file: recheck-upgrade-3 N1; now about 60 MB), and its whole address
   space is capped at its size once started plus 256 MiB (`detectors.SQL_LOADER_ADDRESS`), so
   no sum of statements or scripts passes it. That measured bound is
   what stops `DISTINCT`, a recursive `UNION`, `ORDER BY` or `GROUP BY` over large strings:
   SQLite keeps those tables and its sorter in memory, outside the page limit. SQLite checks
   its progress handler only on jumps, so every statement also runs under an address-space
   limit (the loader's `RLIMIT_AS` lowered to its size plus 128 MiB, restored after; the engine's
   own limits are never changed, so no other thread of the engine and no child it starts meets
   that window: recheck-upgrade-3 N3, where the window was process-wide, another thread's 200 MB
   allocations failed 24 times out of 24 during one statement and a child started then kept a
   limit of about 245 MiB for life): straight-line code such as a function with 999 one-megabyte
   arguments, a 2000-column row or a nested view expanded while it is prepared fails with
   `memory limit` instead of allocating gigabytes. A statement that exhausts the loader's address
   space, by an allocation or by the loader's stack failing to grow (SIGSEGV), ends only the
   loader: that script is refused with `memory limit`, every later script is reported not loaded,
   and a later statement on the connection raises `detectors.SqlMemoryLimit` (recheck-upgrade-3
   N2: in the engine process the same statement killed the read-only audit, rc 139). A loader
   that gives no answer to a script or statement within its own time bound plus 2 seconds
   (`detectors.SQL_LOADER_MARGIN_S`; one long opcode such as `instr` or `replace` over 1 MB
   values never reaches the loader's own checks) is stopped (`time limit`), and so is one that
   does not start or close within 60 seconds; one that cannot start makes
   every schema `loader unavailable`, never a pass. Every form an exhaustion takes on some
   platform (Python's `MemoryError`, `SQLITE_NOMEM` by name or code, an "out of memory" message,
   a killed loader) is `memory limit`, never `schema-error`. A statement runs to its first
   result row and its rows are never read: a schema needs only the statements' effects (an
   `INSERT ... RETURNING` makes all its changes in that first step), and reading the rows of a
   `SELECT` in a schema file is what held 2.4 GB. A refused statement or a script past a bound
   stops that script and is reported as `unsafe-schema-sql` (severity high, `refused` names
   the bound: `size limit`, `work limit`, `time limit` or `memory limit`), by the detectors
   and by the query audit. The caller's own statements on that connection (`EXPLAIN` of the
   target's SQL literals, the probe index of the query audit) run in the loader too, with the
   same bounds, each from its own start; their errors keep their `sqlite3` class, a `memory
   limit` there is an `sqlite3.OperationalError` (`detectors.SqlMemoryLimit`), and one cursor is
   open at a time (a new statement closes the previous one). Where `/proc/self/statm` is missing
   the address-space limit is not applied and the resident bound uses the peak resident size (a
   limitation, recorded here).
4. **PLAN** — one step per area from a bounded generator catalogue (§3), filtered by the
   command's scope (by primary area), ordered with `reasoning.decompose` (areas in the order
   `code, architecture, database, performance, security, ui, assets, tests, docs`, the notes
   last). The ADR (keep the architecture, add only reversible layers) is recorded in memory.
   Every spec NFR is traced to the step or detector that covers it, or marked not addressed.
5. **APPLY** — per step: generate against the current copy; check every path with
   `healing.safe_destination` and the step rules (no edit of existing tests, the manifest or
   the spec; migrations classified; an asset leaves only with proof); run the suite with the
   step's new tests added (they must fail: **red**); apply; run the suite again; gates:
   suite completed, every baseline-passing test passes, every new test passes (**green**),
   every baseline table keeps rows and checksum, Python parses, no new security finding,
   functions and routes preserved, test files byte-identical, every asset present or backed up.
   Any failed gate rolls the step back and the rollback is verified against the pre-step tree.
6. **REGRESSION** — final suite; data, assets, functions, routes, test oracle; the target's
   snapshot re-taken; `upgrade.patch` applied to the original text files gives the upgraded
   ones and `rollback.patch` restores them (`healing.apply_patch`); a full restore (reverse
   text, original bytes from `rollback/`) of a copy of the upgraded tree reproduces the
   original snapshot exactly. `reasoning.validate_decision` accepts the result only with
   supporting evidence for every critical criterion (no test regression, data preserved,
   assets recoverable, functions preserved, original unchanged, rollback verified).
7. **REPORT** — artifacts in the run directory: `upgraded/`, `upgrade.patch` (or
   `rejected.patch`), `rollback.patch`, `rollback/<file>` (original bytes, databases
   included), `backup/<asset>`, `receipts.json`, `report.json`, `memory/` and
   `memory-checkpoint.json`. Status: `upgraded`, `upgraded-with-rejections`,
   `partially-upgraded` (requested additions not implemented), `no-change`, `rejected`,
   `blocked`; `audited` in audit mode.

Audit mode («افحص», «راجع», `audit`, `review`…) runs ROUTE, a static BASELINE (no tests),
AUDIT and PLAN on the target itself and writes nothing anywhere: not the target, not
`workdir`, not memory; detectors run without a sandbox and open every SQLite file with
`mode=ro&immutable=1` (a plain `mode=ro` open of a WAL database creates its `-shm`), so a
database with a pending `-wal` is reported from its main file with `complete: false`. The
report carries the proof (`target_unchanged`, `workdir_untouched`, and `files_written`,
the number of target files and `workdir` entries the before/after comparison found
added, removed or changed); the summary says "nothing was changed" only when that
comparison is clean. In upgrade mode the detectors run on a disposable copy of the
isolated copy, never on the target, and the summary says "the original system is
unchanged" only when the `original-unchanged` check passed.

Each receipt is `{stage, step, status, input_sha256, output_sha256, source_sha256,
side_effect, at, previous_sha256, receipt_sha256}`; the chain is deterministic for a fixed
`now`.

## 3. Step catalogue (deterministic; anything else is reported, not guessed)

| Step | Area | Precondition | Change | New tests |
|---|---|---|---|---|
| `code-repair-defects` | code | medium+ detector findings or failing baseline tests | `healing.heal` on a copy of the current tree; its validated files | the failing tests themselves |
| `security-input-validation` | security (+architecture, code) | spec entity, declared app convention, write handler without a 4xx path | `validation.py` generated from the spec fields (required, type, max, values, defaults) and a guard at the top of each handler | spec acceptance criteria for the route (`with a valid body`, `without X`, `with X=V`, `with X longer than N characters`) plus a non-object body |
| `ui-accessibility-rtl` | ui | template without `lang`/`dir`, viewport or labels | `lang`/`dir` (page language from its text, else the spec), viewport meta, `<label for>` with the spec field label, `required`/`maxlength` from the spec | every template: lang/dir consistent, viewport, every control labelled; the spec's page criterion through `dispatch` |
| `performance-query-indexes` | performance (+database) | filtered literal with a full `SCAN` | index chosen by `reasoning.trade_off` (scan avoided 0.5, sort avoided 0.3, write overhead 0.2) over measured plans; `migrations/NNNN_*.sql` and `.down.sql`; `CREATE INDEX IF NOT EXISTS` appended to the schema file that defines the table; the migration applied to every database with the table | the query plan uses the index (and no temp sort when chosen); the index exists in the shipped data |
| `assets-backup-unused` | assets | an asset with `proof: no-internal-reference` | the asset is copied to `backup/`, verified by SHA-256, then removed from the copy | — (structural proof) |
| `requested-<id>` | caller's | `extra_steps` | `replace` (exactly one occurrence), `add-file` (new only), `migration` | caller-supplied, must be red then green |
| `docs-upgrade-notes` | docs | at least one applied step | `UPGRADE.md` (Arabic and English): steps, migrations, backups, unmet requests, rollback | — |

Migrations accept only `CREATE [UNIQUE] INDEX`, `DROP INDEX`, `CREATE TABLE`, `CREATE VIEW`,
`DROP VIEW`, `ALTER TABLE … ADD COLUMN` and `PRAGMA user_version = N`, after comments are
stripped. `DROP TABLE`, `DELETE`, `UPDATE`, `INSERT`/`REPLACE`, `ALTER … DROP/RENAME`,
`VACUUM`, `ATTACH`, other pragmas and triggers are refused. Independently of the classifier,
the migration runs in a transaction on a scratch copy and is refused when any baseline row is
lost or changed; a `down` migration must restore the schema, the `user_version` and the data.

## 4. Guarantees (enforced in code, each covered by a test)

- **No loss of data**: every baseline table keeps its row count and the SHA-256 of its rows
  over the original columns after every step and at the end; data-losing migrations are
  refused statically and dynamically; the original database bytes are kept in `rollback/`.
- **No loss of functions**: every baseline top-level function, class, method and route still
  exists; existing test files are never edited; every baseline-passing test passes after every
  step (a step that breaks one is rejected and rolled back, verified).
- **No loss of assets**: an asset leaves the copy only with a `no-internal-reference` proof and
  a SHA-256-verified backup; referenced assets are untouched.
- **Never in place, never from scratch**: the target snapshot is identical before and after;
  `workdir` inside the target, empty or missing targets and build commands are refused.
- **Only the copy is written**: every write goes through `healing.safe_destination`
  (absolute paths, `..`, symlinks and escapes are refused).
- **Offline and non-production**: no deployment, no production, no network (policy refusal;
  target code runs behind the loopback-only socket guard), no shell, no model or provider call.
  Deterministic results and measured durations are labelled separately; nothing is simulated.
- **Improvements are proved**: a step's new tests must fail before it and pass after it.

## 5. Scenario B evidence (`tests/test_upgrade_engine.py`, 45 tests)

On the fixture, «طور نظام إدارة المهام بالكامل» and "Upgrade the task management system
completely" apply the same five steps (identical diffs apart from the notes). The 11 original
tests pass after every step; 10 new tests (6 validation, 2 accessibility, 2 query plan) were
red before and green after; the 300 rows keep their checksum through migration `0001`, whose
down migration is verified; `static/old-banner.png` moves to `backup/` while the referenced
logo and stylesheet stay; the fixture is byte-identical; the patch, the reverse patch and the
full rollback verify; the upgraded copy's 21 tests also pass when re-run independently.
Negative cases: audit commands write nothing (not even `workdir`); a step that breaks
`test_health` is rejected and rolled back; `DROP TABLE` and `DROP COLUMN` migrations are
refused with the data intact; a `DELETE` is still refused when the static guard is bypassed;
writes to `../../escape.txt` and to an absolute path are refused; editing an existing test is
refused; a test reaching 203.0.113.7 fails with the guard's `PermissionError`; release,
deploy, production, build, network and in-place policies, breaking requests, unsafe workdirs
and malformed steps are refused before anything is created.

## 6. Limits

- The generators are a bounded catalogue. Input validation needs the declared dispatch
  convention and a spec; other frameworks get the audit and the plan, not code. Structural
  additions requested by the command (a new field, entity or feature) are reported as unmet,
  never half-implemented; breaking changes are refused, and so are requests the parser cannot
  settle or a remove/exclude request it does not reflect (for example removing a locale). Every
  word of the command must be accounted for: a clause the parser ignores ("get rid of the
  Arabic locale", «وامسح اللغة العربية», "rename the tasks entity to jobs") stops the run before
  anything is copied. The `requested-changes-met` check is true only for an `ok` request (or no
  specification) with nothing unmet. A remove verb that is not a command ("members can delete
  their own tasks") is not an exclusion; the permission it states is still not in the diff, so
  that command is unsettled too. Without a specification the target's name is unknown: up to
  three words right after the command verb are taken as that name.
- Engine requests are the engine's own steps named in the command: "remove unused assets"
  (`assets-backup-unused`), "remove slow queries" (`performance-query-indexes`) and "remove
  dead code". Their area joins the run's scope. Each is met only when the upgraded copy is
  verified: no unreferenced asset left, no filtered full-table scan left, no dead-code finding
  left. The upgrade keeps every function, so existing dead code is reported as unmet, never
  deleted. A removal runs on over coordinated conjuncts and comma-separated items with an
  elided verb, up to the next verb, clause break or signal, and inside it a data-bearing item
  (field, column, attribute, table, entity, record, row, locale, language, role, data, database
  and their Arabic forms), the target itself (app, system, project, platform, service, tool)
  or a pronoun is never a function word: "remove unused code and fields", «واحذف الكود الميت
  والحقول», "remove dead code, fields and columns" or "remove dead code and the whole app" is
  a removal the diff must reflect, so it stops the run. After a link word the same nouns say
  where to remove from ("remove dead code from the system", «من النظام»); a conjunct or a
  comma item after such a phrase is an object again ("from the app, fields, columns", «في
  التطبيق، الحقول»). "new" inside a removal is an adjective ("and new fields"), not its end. A
  removal still open where its sentence ends goes on into the next one when that starts as its
  continuation, with a coordinator or an attached و/ف ("remove dead code. And the fields.",
  «. والحقول.», "; also fields", a new line "and the fields"). A conjunct of function words
  alone ("and all", «والكل») names nothing the parser can decide, so the request is unsettled
  rather than met (recheck-upgrade-3: these 13 phrasings had ended `upgraded` with
  `requested-changes-met` true). Arabic wording with «غير» (for example «غير المستخدمة») is refused by the router as
  a negation before this check; «المهملة» is accepted.
- Asset non-use is a static proof over internal references; external links to a served file
  cannot be ruled out (hence the backup); directory listings in code make it unprovable.
- Data proofs cover SQLite files only; other stores are copied and hashed but not compared
  row by row. Index choice uses query plans over the declared schema, not production data
  distributions; measured timings are not used as gates. A database left with a hot
  rollback journal (a crashed write) or a journal carrying a super-journal record, or with a
  `-wal` whose header does not verify, is refused before SQLite opens it: the engine never
  rolls back a journal it did not create. The owner recovers it with the application first.
  A `-journal`, `-wal` or `-shm` that is not a regular file (a directory, a named pipe, a
  socket, a device) is refused from its `lstat` before anything opens it; the main file and
  the `-wal` are copied into staging only as regular files opened `O_NONBLOCK` and
  `fstat`-ed first, and the target itself is snapshotted and copied with the same check.
  A database listed in `gaie-upgrade.json` that is a symlink, or lies under a symlinked
  directory, is refused before anything is copied (it would otherwise leave the data proof);
  a listed database that does not exist is named in `baseline.databases_missing`. A listed
  database that exists but that the engine never copies or reads (under a `SKIP_DIRS`
  directory such as `venv/` or `node_modules/`, behind a symlink that appeared after that
  check, with a compiled-cache name, or not a regular file) is `baseline.databases_skipped`
  (`skipped-by-policy`, with the reason): the data proof lists it as not preserved, so
  `data-preserved` is false and the upgrade ends `rejected`; the audit and upgrade summaries
  name it.
- Template fixes never invent content: images without `alt` are reported for the owner. Label
  text comes from the spec, otherwise from the control's name.
- Tests prove only what they check; a validated upgrade is not a release approval. Only
  Python `unittest` suites run, inside `detectors.Sandbox` (Python-level socket guard, not an OS
  sandbox).
- Not registered yet: the control-plane record (`governance/engines.json`) and the layer
  interfaces (`governance/layers.json`) are owned by the integrator; `ENGINE_ACTIONS` and the
  contract test give the record to add.
