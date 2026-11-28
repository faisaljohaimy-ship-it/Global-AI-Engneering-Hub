# Security Governor (layers L01 and L09)

Code: `engineering_os/governor.py`. Evidence: `tests/test_governor.py` (acceptance Scenario E),
`tests/test_isolation_enforcement.py` and `docs/evidence/gaie-20-layers/isolation.json` (what this
host enforces, measured with real children per launcher; see §10).
Contracts: `docs/specs/gaie-20-layers/CONTRACTS.md` §2–§4, validators in `engineering_os/contracts.py`.

The governor is the code that stands between an agent and an engine action. It is deny by
default and fail closed: every refusal raises `GovernorDenied` (a `PermissionError`) whose
`reason` is a short machine-readable word. No rule here is enforced by a text instruction;
each rule below names the test that proves it.

## 1. Public API

```python
GovernorDenied(PermissionError)            # .reason (machine word), .detail (never a payload or secret)

check(grant, engine_id, action, action_spec, *, paths=(), approval_token=None, now=None, base=None)
    -> {"allowed": True, "grant_id": str, "side_effect": str, "reason": "granted" | "approved"}
check_payload(payload) -> None             # GovernorDenied("secret-in-payload") on a credential look-alike
audit(state_dir, event, *, now=None) -> None
verify_audit(state_dir) -> int             # records in an intact chain
approval_token_sha256(token) -> str        # the digest a grant's approval stores
payload_sha256(payload) -> str
sandbox_run(cmd, *, cwd, timeout, network=False, env_allow=(), allowed_paths=(), read_paths=(),
            cpu_seconds=None, memory_mb=1024, file_mb=64, nofile=256,
            require_fs_isolation=False, read_only=False, loopback=False, disk_mb=None)
    -> {"returncode", "stdout", "stderr", "limit", "network_isolated", "fs_isolated", "mounts"}
       # mounts: the mount table pid 1 read back on the full tier; None on the plain tier
isolation_probe() -> dict                  # measured once per process; decides the sandbox tier
isolation_report() -> dict                 # public-safe form written to isolation.json
```

The keyword arguments after `paths`/`now` and after `allowed_paths` are optional additions.
Callers that use only the arguments of the shared brief get the defaults shown.

## 2. Reasons

| reason | raised when |
|---|---|
| `invalid-grant` | `contracts.validate_grant` fails, `expires_at` is not a real date, or a relative grant path climbs with `..` or resolves outside `base` |
| `invalid-action-spec` | the spec is not an object, its `side_effect` is unknown, or it names an unknown permission |
| `invalid-time` | `now` is not an aware/naive datetime, ISO-8601 text with an offset, or epoch seconds |
| `grant-expired` | `now >= expires_at` (the expiry second itself is already expired) |
| `engine-not-granted` / `action-not-granted` | the engine, or the action under it, is not in `grant["engines"]` |
| `side-effect-exceeds-grant` | `side_effect_rank(action) > side_effect_rank(max_side_effect)` |
| `approval-missing` | a gated class (`external-write`, `production`) has no token, or no approval names this engine, action and class |
| `approval-mismatch` | approvals for this engine/action/class exist but none carries the token's digest |
| `invalid-path` / `path-outside-grant` | a path is malformed / resolves (realpath) outside every granted path |
| `secret-in-payload`, `invalid-payload`, `payload-too-large` | `check_payload` found a credential, cannot scan the value, or the value exceeds 8 MiB of text |
| `invalid-audit-event`, `audit-in-repository`, `audit-failed`, `audit-tampered` | `audit`/`verify_audit` refusals |
| `invalid-command`, `invalid-env-name`, `invalid-limit`, `allowed-path-too-broad`, `network-isolation-unavailable`, `sandbox-setup-failed`, `invalid-sandbox-mode`, `filesystem-isolation-unavailable` | `sandbox_run` preconditions and refusals (§7) |

## 3. `check` — decision order

1. `validate_grant` (any exception, any field) → `invalid-grant`.
2. The action spec gives the side-effect class → `invalid-action-spec`.
3. Expiry against `now` (default: the real UTC clock; a naive datetime is read as UTC).
4. Engine granted, then action granted.
5. Rank of the class ≤ rank of `max_side_effect`. `production` is the top rank, so only a
   grant whose `max_side_effect` is `production` can pass this step for a production action.
6. Gated classes need an approval whose `engine`, `action` and `side_effect` all match and
   whose `token_sha256` equals the digest of `approval_token`. Digest is
   `approval_token_sha256(token)` = SHA-256 of the token's UTF-8 bytes. Also accepted, for
   callers that hash with the shared helper: `contracts.sha256(token)` (SHA-256 of the JSON-quoted
   text). Both forms need the token itself. Comparison is constant-time.
7. Paths: see §4.

`action_spec` must come from the validated engine registry (`governance/engines.json`), never
from the requesting agent. The governor cannot detect a caller that lies about the class.

## 4. Paths and the base directory

- `base` (keyword) is the directory relative paths resolve against. **Default: the current
  working directory at call time.** It is realpath'ed first.
- Relative grant paths are joined to `base` and realpath'ed. They must not contain `..` and
  must resolve inside `base`. If they don't, that is `invalid-grant`. Absolute grant paths are realpath'ed as given.
- Every requested path is joined to `base` (absolute paths stay absolute) and realpath'ed. It
  must equal a granted root or lie below it (component-wise: `workspace-evil` is not inside
  `workspace`). `..`, absolute paths outside the grant, symlinks (file, directory, relative,
  dangling) that point outside are all refused. A symlink that stays inside is allowed.
- `paths` must be a list or tuple. A bare string is refused as `invalid-path`, so it is never iterated
  character by character.

Tests: `CheckTests.test_paths_inside_the_grant_are_allowed`, `…test_traversal_absolute_and_prefix_paths_are_refused`,
`…test_symlink_escapes_are_refused`, `…test_grant_paths_resolve_under_the_base_and_absolute_grants_are_honoured`,
`…test_default_base_is_the_current_directory`.

## 5. `check_payload`

Walks the payload (keys and values, nested lists/dicts, text and bytes) and also scans its
canonical JSON. It uses the repository's own scanner, `scripts/security_scan.secret_findings`:
private-key PEM headers, GitHub (`gh?_…`, fine-grained PAT), AWS access-key ids,
OpenAI/Anthropic `sk-…` keys, Slack `xox?-…`, Google, Stripe, Supabase, bearer tokens,
credential URLs, token query strings, JWT service roles and quoted `api_key = "…"`-style
assignments. A hit raises `secret-in-payload`. The detail lists rule names only, never the value.
Values that are not plain JSON data (non-text keys, objects, NaN/Infinity, nesting deeper
than 64) are refused as `invalid-payload`, because what cannot be scanned is not passed.

Tests: `PayloadTests.*`. The look-alike tokens are built at run time from fragments; none is tracked.

## 6. `audit`

`<state_dir>/governor-audit.jsonl`. One canonical-JSON line per decision:
`seq, at, decision, reason, grant_id, engine, action, side_effect, payload_sha256, prev_sha256,
record_sha256`.

- The payload is hashed (`payload_sha256`), never written. Any other field of the event
  (tokens, paths, prompts) is dropped. Text fields that look like a credential are written
  as `[redacted]`. Fields are truncated, and non-text values are written as `[invalid]`.
- `decision` is `allow`/`deny`, or is derived from `allowed: bool` (so a `check` result plus
  `engine`/`action` is a valid event). Anything else is `invalid-audit-event`.
- Append-only: the log is opened with `O_NOFOLLOW` relative to a descriptor of `state_dir`, which
  must not pass through a symlink and must be caller-owned with no group/other bits (created 0700
  when missing). The log must be a regular, caller-owned, single-link file without group/other
  bits, checked after open and again under the exclusive `flock` (`audit-failed`); the append is
  `O_APPEND` and is followed by `fsync`. Each record carries the previous record's hash.
  `verify_audit` opens the log the same way under a shared `flock` (`audit-tampered`), returns 0
  when it is missing, recomputes the chain and raises `audit-tampered` on an edited, removed,
  reordered or truncated line. An incomplete last line also blocks further appends.
- `state_dir` must not lie inside a Git work tree (`audit-in-repository`). The log is private
  state, never repository content.

Tests: `AuditTests.*` (no payload text, no token, no path in the file; chain; tampering;
4 concurrent writers × 20 records give one valid chain; symlinked log refused).

## 7. `sandbox_run`

### Preconditions (every host)
`cmd` is an argv list (no shell string). `timeout` and the limits are finite numbers in range.
`allowed_paths` and `read_paths` exist. They may not be `/`, contain a system directory, or lie in
`/proc`, `/sys` or `/dev`. `cwd` (realpath'ed, so a symlink cannot escape) is a directory inside an
allowed directory. `env_allow` holds variable names. Tests: `SandboxArgumentTests.*`.

**Strict profiles** (`require_fs_isolation=True` for governed execution, `read_only=True` for
audits) refuse with `invalid-sandbox-mode`: `network=True` or any `env_allow`; `/tmp`, `/var/tmp`
or the caller's home as an allowed or read path; anything but exactly one private (caller-owned,
no group/other bits) writable workspace that does not overlap a read path; with `read_only`, any
writable path, and `cwd` must lie under `read_paths`; a hard-linked file or a special file (FIFO,
socket, device) in the scope, and a `.git` that is not a single-link pointer file. They never run
on the plain tier (`filesystem-isolation-unavailable`). Tests: `StrictSandboxTests.*`.

**`loopback=True`** (non-strict full tier only) gives the sandbox's own network namespace a
working `lo`: a server and a client inside one sandbox reach each other on 127.0.0.1, while the
host's loopback and every host address stay unreachable (errno 101). It is the profile for
untrusted target code, so `/etc` is hidden there as in the strict profiles. It is refused with
`network=True` or a strict profile (`invalid-sandbox-mode`; the strict seccomp filter denies
sockets anyway) and on the plain tier (`network-isolation-unavailable`). Tests:
`LoopbackSandboxTests.*`.

**Socket family filter** (every run without `network=True`, both tiers; review-f5 F5E-1). A network
namespace does not isolate every socket family: on this Firecracker host a loopback run and a default
no-network run each created an AF_VSOCK stream socket and connected to CID 2, the hypervisor host, which
answered (ECONNRESET); NETLINK_SOCK_DIAG and generic netlink sockets opened as well. Before the command
starts (in the child, before `unshare` or the command is executed) the governor installs a seccomp program
(`_socket_filter`, after `PR_SET_NO_NEW_PRIVS`) that every process of the run inherits: only AF_UNIX,
AF_INET, AF_INET6 and AF_NETLINK with NETLINK_ROUTE can be created, any other `socket()` fails with
EAFNOSUPPORT (AF_VSOCK, AF_PACKET, other netlink protocols, ...), `io_uring_setup` fails with ENOSYS (an
io_uring could create sockets the filter never sees), `socketcall` fails with ENOSYS where the architecture
has it, and a system call of another architecture (x86 x32 included) ends the process. A machine without a
program in `SOCKET_FILTER_ARCH` is refused (`network-isolation-unavailable`). Measured after the fix: the
same runs get EAFNOSUPPORT for AF_VSOCK, a loopback server and client still talk, `network=True` runs are
unchanged. Tests: `tests/test_sec_fixes_3_sockets.py`.

### Environment
Empty, then `PATH=/usr/local/bin:/usr/bin:/bin` and `LANG=C` (cage's environment),
`HOME=<cwd>`, and the parent's value of each name in `env_allow`. Nothing else is inherited,
so parent secrets never reach the command. Test: `SandboxTests.test_parent_secrets_do_not_leak_into_the_environment`.

### Limits and process group (reused from `swarm/phase3/cage.py`)
`cage._child` sets RLIMIT_CPU (default `ceil(timeout)`), RLIMIT_AS, RLIMIT_FSIZE (also caps
captured stdout/stderr, which go to unlinked temporary files), RLIMIT_NOFILE and no core files.
The process runs in its own session/process group, which `cage._kill` kills whole on timeout and
after every run. The module is loaded by path under a private name. It is read, never modified or copied.
`limit` is `"timeout"`, `"cpu"`, `"file"`, `"disk"` or `None`.

Output and disk caps (recheck-security item 3). Only the last `OUTPUT_TAIL_BYTES` (1 MiB) of each
captured stream is read back and decoded (invalid UTF-8 becomes U+FFFD); a longer stream starts with
the line `[governor: the first N bytes of this stream were dropped]`. Measured with the reviewer's
case (2 x 32 MiB of non-UTF-8 output through `detectors.Sandbox`): parent maximum RSS 23 -> 32 MB,
was 23 -> 285 MB. The writable `allowed_paths` may grow by `disk_mb` at most (default
`DISK_FACTOR * file_mb` = 8 x `file_mb`; `detectors.Sandbox` passes `file_mb=32`, so 256 MiB): their
allocated size (`st_blocks`, each inode once, links not followed) is polled while the run lasts, at
least 50 ms apart and with at most a tenth of the time spent walking, and the whole process group is
killed past the cap (`limit` `"disk"`). A run that ends between two polls above the cap is recorded
the same way; a run can overshoot by what it writes between two polls (measured: 12 x 31 MiB through
`detectors.Sandbox` stopped at 263 MiB, status `crashed`; was 373 MiB kept). Each poll also adds the
space of regular files on the writable paths' filesystems that the launched process or any descendant
(from `/proc`) holds open after their last name was removed (recheck-security-2 item 5: 12 x 31 MiB
opened, unlinked and kept open held 372 MiB past the 256 MiB cap and the run ended normally; now
`limit` `"disk"`, status `crashed`); the run's own captured stdout and stderr are not counted. A
deleted file that is only mapped is counted where this process may read `/proc/<pid>/map_files`
(root), and on the plain tier a process that left the run's process tree is not followed (no pid
namespace); each such file stays bounded by RLIMIT_FSIZE. The poll's cost is bounded whatever the
run does (recheck-security-3 F2: 300 processes holding 1000 descriptors of `/dev/null` each stretched
every poll, the next one waited 10 x as long, and 400 MiB of named files sat 12 s past a 32 MiB cap,
then were deleted before the run ended normally): the run's processes are found through
`/proc/<pid>/task/<tid>/children`, the descriptor scan reads at most `DISK_HELD_ENTRIES` (32 768)
entries (processes, threads, descriptors and mappings together) and a run that holds more cannot be
measured and is killed (`limit` `"disk"`; measured: that run now ends after 0.4 s, before writing),
and only the walk of names sets the pace (the next poll waits 10 x the walk, at most
`DISK_POLL_MAX_SECONDS`, 1 s). A governor without root (a CI runner) could still be passed by two means
(review-f5 F5E-3, measured as `nobody`: 12 MiB in a directory the run then made mode 000, and 3 x 3 MiB files
the run mapped, unlinked and closed, both ran to the end against an 8 MiB cap): the walk skipped what it could
not read, and `/proc/<pid>/map_files` cannot be opened without CAP_SYS_ADMIN. Now a directory or entry the walk
may not read is never skipped: the walk is redone in a user namespace whose root is this user
(`unshare --user --map-root-user`, where it holds CAP_DAC_READ_SEARCH over what this user owns, so nothing is
changed), and the run is unmeasurable (killed, `limit` `"disk"`) when that namespace cannot be made or an entry
is still unreadable; root gets that answer at once. A deleted file on a watched filesystem that
`/proc/<pid>/maps` names and whose size cannot be read makes the run unmeasurable too. Both runs now end with
`limit` `"disk"`; a mode-000 directory under the cap runs normally (its polls are slower, about one namespace
start each). Writable paths of more
than `DISK_WALK_ENTRIES` (250 000) entries cannot be measured and are refused (`invalid-limit`) before
anything starts. Callers see `"disk"` in `limit`; `detectors.Sandbox` and `layers._run` treat only
`"timeout"`/`"cpu"` specially, so a killed run reaches them as a crash without a result. Not counted (see
Non-guarantees): a deleted file whose only reference is a descriptor in flight in a unix socket's queue
(SCM_RIGHTS); on a stacked filesystem (e.g. overlayfs) whose maps entries name another device than `st_dev`
of the writable path, an unsized deleted mapping may go unmatched (not measured here: this host is ext4). Tests:
`tests/test_sec_fixes_2_governor.py`, `tests/test_sec_fixes_3_disk.py`.

### Tiers
`isolation_probe()` runs once per process. When `unshare` can make user, mount and pid
namespaces, it runs the full sandbox on a probe program and checks the walls from inside and
from the host. If every wall holds, the tier is **full**. Otherwise it is **plain**.

**Full tier** (this host). The command line is
`unshare --user --map-root-user --mount --propagation private --pid --fork --kill-child [--net] -- python3 -I -B -S -c <governor._sandbox_init> <spec>`.
As pid 1 of the new pid namespace, `_sandbox_init`:

1. opens every bind source as an `O_PATH` handle and checks that its real path is exactly the
   expected realpath (a path swapped for a symlink after the caller's check is refused);
2. builds a new root on a private tmpfs. It contains: `/usr /etc /bin /sbin /lib*` and
   `read_paths` bound read-only, `nosuid,nodev`; the install prefix of `cmd[0]`
   when it is outside the system directories (e.g. `/opt/node22` for `node`), read-only.
   Strict calls omit `/etc`, mount for `cmd[0]` and the hub's interpreter only their bin directory,
   standard library and linked libraries (see Program mounts of strict runs) and mount a linked
   worktree's `.git` pointer read-only;
   `allowed_paths` bound read-write, `nosuid,nodev`; a fresh `/proc` of the pid namespace,
   read-only; a private `/dev` holding only null, zero, full, random, urandom, tty (no block
   devices) and a private `/dev/shm`; and a private 64 MiB `/tmp`;
3. `pivot_root`s into it and detaches the old root, so the host tree is not in the namespace at all,
   then remounts `/` read-only;
4. with `loopback=True`, sets `IFF_UP` on `lo` (one `SIOCSIFFLAGS` ioctl) and detaches the `/etc`
   bind mount; strict calls re-inspect the mounted workspace;
5. empties the bounding set, sets locked securebits (no root privilege on exec), clears ambient
   and all capability sets, and sets `PR_SET_DUMPABLE 0` and `no_new_privs`; strict calls then
   install a seccomp filter that denies `socket` and `io_uring_setup` (EPERM), on top of the socket
   family filter every run without network already carries;
6. forks the command (as pid 2), reaps every child, reports the command's real wait status
   through a close-on-exec pipe, and exits. That ends the pid namespace, which kills anything the
   command left behind.

Without `network=True` the namespace has only loopback, down unless `loopback=True`: no host
port, no public host, no DNS, and the abstract unix sockets of the host are not reachable.

**Plain tier** (hosts without user namespaces, e.g. AppArmor-restricted CI). The same
preconditions, environment, limits and process group. The network is cut with cage's root
network namespace or `unshare --user --map-root-user --net`. If neither works and
`network=False`, the call is refused (`network-isolation-unavailable`): it never runs silently
with network. `fs_isolated` is `False`: there writes are limited only by ordinary file
permissions of the calling user. Strict calls are refused (`filesystem-isolation-unavailable`)
and so is `loopback=True` (`network-isolation-unavailable`); neither enters the plain runner.
Tests: `SandboxArgumentTests.test_fallback_tier_reports_no_filesystem_isolation_honestly`,
`StrictSandboxTests.test_strict_audit_and_agent_never_enter_plain_runner`,
`LoopbackSandboxTests.test_loopback_argument_is_checked_on_every_host`.

### Callers that run target code

| caller | profile | where the full tier is missing |
|---|---|---|
| `quality-assurance.run-tests` (`adapters.py`) | strict, hub read-only, one private temp workspace | refused |
| `WorkspaceSupervisor.run` (`workspace_policy.py`) | strict, the assigned worktree as the one workspace | refused |
| `detectors.Sandbox` (self-healing, upgrade, runtime detectors; SEC-07) | loopback: target read-only, one fresh writable directory per run, exact environment via `env -i`, HTTP probes sent from inside the sandbox | each run returns `status: "refused"` and executes nothing; `isolation="process-only"` is an explicit opt-in that writes an allow record to the governor audit log in the sandbox scratch directory and is recorded in every result |
| `layers._run` (`layers.verify`; SEC-12) | strict (repository read-only, and the git metadata of a linked worktree only when the untracked `.git` pointer names a real one: its git directory is `<common>/worktrees/<name>`, its `commondir` resolves to that `<common>`, its `gitdir` file points back to this work tree, `<common>` holds `HEAD`, `objects/` and `refs/`, and neither is a home directory, holds one or lies in a hidden directory of one; otherwise nothing is mounted and the row's `isolation.git_metadata` says why (recheck-security-3 F1: `gitdir: ~/.ssh` mounted the key directory); `/etc/ld.so.cache` and `/etc/alternatives` only), exact environment (PATH, private HOME and TMPDIR, LANG); no whole install prefix is a read path (recheck-isolation-2 item 4): the governor mounts the hub interpreter itself, a tool the tests start by name (`layers.TOOLS`, node) adds only its bin directory (a directory named `bin` or `sbin`: a node binary at `/opt/app/node`, or reached through `/opt/app/bin/node -> ../node`, is not mounted, so `/opt/app` and its `.env` stay hidden; recheck-security-3 F5), only from outside every home directory and where no non-root user can change it or a directory above it, and never a whole top-level directory such as `/opt`, `/srv` or `/var` or one that holds a scratch root or a home directory (`governor._mountable_prefix`; recheck-security-2 item 3: a node binary directly in `/opt` or `/srv` exposed that whole directory); nothing of a virtual environment is mounted: the children and the tier probe run the interpreter file itself (recheck-security-2 item 2: with the launcher the probe measured plain on a full host) | refused (the row is an error and the layer is not VERIFIED; recheck-security-2 item 2) unless the operator sets `GAIE_LAYERS_PROCESS_ONLY=1` in the hub's environment, which runs them in the same scrubbed environment (TMPDIR is then the host's temp directory) as a plain subprocess; every test row and the receipt's `execution` record the profile, tier and reason. Files on `layers.PROCESS_ONLY_TESTS` (measured: the cage's chown, and tests whose subject builds its own governor sandbox, which cannot be nested) run that way on every host, but only while the file's bytes and every fixture tree it executes match the SHA-256 digests recorded at its review (keyed by path and digest; recheck-security item 1). A matching file runs from the bytes that were hashed, under `python -I`, with `tests/` off `sys.path` (a planted module or `__pycache__` entry beside it is not executed), the repository root last on `sys.path` and every standard module's name resolved in the standard library only, wherever the test puts a package root later; no test or interface probe starts while an untracked file at the repository root is named after a standard module, and a run that had one on its `sys.path` is an error (recheck-security-2); an edited one runs strict, and its row's `isolation.exception` names what changed; a fixture swapped during the run makes the row an error. `layers.exception_digests()` prints the digests a reviewed change needs. The reviewed files and the repository modules they import still run outside the sandbox, so SEC-12 reads mitigated while the list is non-empty |

Tests: `tests/test_isolation_enforcement.py` (`Sec07Tests`, `Sec12Tests`, `PropertyMatrixTests`).

### What the tests prove on this host (full tier)

| wall | test |
|---|---|
| writes land only in `allowed_paths`; `/usr`, `/etc`, `/` and other host directories are refused; `/tmp` is private and vanishes | `SandboxTests.test_writes_land_only_in_allowed_paths` |
| host files outside the sandbox (other temp dirs, `/root`, the repository) do not exist inside; `/dev` has no block devices | `…test_host_files_outside_the_sandbox_are_not_even_readable` |
| `read_paths` readable, never writable | `…test_read_paths_are_visible_but_read_only` |
| all capability sets zero, `NoNewPrivs` 1; remount rw, tmpfs over `/usr` and umount `/proc` fail; remount rw fails also from a nested user namespace (its copied mounts are locked); `/proc` read-only, `/sys` absent; pid 1's fds cannot be opened | `…test_no_capability_no_remount_no_kernel_writes` |
| no loopback/host listener, public IP or DNS without `network=True`; the same program connects with `network=True` | `…test_no_network_unless_asked` |
| a host unix socket outside the sandbox is out of reach | `…test_host_unix_sockets_are_out_of_reach` |
| host pids invisible; a `setsid` background child does not survive the run | `…test_own_pid_namespace_and_nothing_survives_the_run` |
| timeout, CPU, memory and file-size limits | `…test_timeout_and_cpu_limits_are_enforced`, `…test_memory_and_file_size_limits_are_enforced` |

### Program mounts of strict runs (pr30-isolation recheck item 1)

Strict calls hide `/etc` and everything outside `/usr /bin /sbin /lib*`, the workspace and
`read_paths`. The governor resolves `cmd[0]` on the host and pid 1 executes that real file
(argv[0] unchanged). For that file, and for the hub's own interpreter (it is pid 1 and imports C
modules such as `resource` after `pivot_root`), the governor adds read-only only what starts them
when they lie outside those directories:

- the directory holding the file when it is named `bin` or `sbin`, otherwise the file alone;
- for a Python interpreter (`<prefix>/bin/pythonX.Y`, or a file that links `libpythonX.Y`), the
  standard library directory `<prefix>/lib*/pythonX.Y`, which holds `lib-dynload` and
  `site-packages`;
- the ELF interpreter and every shared library reached through `DT_RPATH` or `DT_RUNPATH`
  (`$ORIGIN` expanded; an entry with `$LIB` or `$PLATFORM` is not searched), recursively. The ELF
  headers are parsed as data within fixed bounds; nothing is loaded or run (no `ldd`). A library
  reached through a link is mounted as its file at the path the loader opens. A "library" that is
  not an ELF file is refused, never mounted.

`share/`, `etc/`, `include/` and the rest of an install prefix are never mounted. A program or
library under a home directory (`/root`, `/home`, `$HOME` and every account's home except `/` and
system directories) or in a directory that a non-root user can change (another owner, a group or
world write bit, or an access ACL on it or any directory above it) is refused with
`program-not-visible` before launch. The hub's own interpreter is exempt from that ownership rule
(GitHub runners keep it in `/opt/hostedtoolcache`, which the runner user owns), not from the
breadth rule: no mount is `/`, a top-level directory such as `/opt`, a system directory or a
directory holding `/tmp`, `/var/tmp` or a home directory, and none may overlap the workspace.

Before this, a strict run mounted the whole prefix (the parent of `bin/`) and accepted one inside
the home directory: a child started as `<prefix>/bin/tool` printed a secret planted in
`<prefix>/share/keyrings/`, and `/root/.cargo/bin/cargo` would have mounted `/root/.cargo`. Measured
after the change: on this host `node` (`/opt/node22/bin/node`) sees `/opt/node22` as `bin` only;
`/usr/bin/python3`, `cc --version` and `/opt/ruby-3.3.6/bin/ruby` (its `libruby` reached through a
`DT_RUNPATH` link) run; with the hub interpreter in a CI-shaped `/opt` stand-in (a static build, and
one with a shared `libpython` and `DT_RUNPATH $ORIGIN/../lib` as on GitHub runners) a strict child
of that interpreter imports `ssl`, `sqlite3` and `decimal` and sees `bin` and `lib` only, with the
planted `share/` and `etc/` secrets absent.

Every result of the full tier carries `"mounts"`: the table pid 1 read back from
`/proc/self/mountinfo` before the command started (`[path, path inside its filesystem, type, ro|rw]`,
the symlinks of the system directories and the library aliases); `None` in the plain tier.
`isolation_report()` records the table of one strict run of the hub's interpreter with the
workspace and private paths masked, the flag
`strict_mounts_only_bin_stdlib_and_linked_libraries`, and what stays visible: the whole bin
directory of such a program and the whole standard library directory (site-packages included).
Loopback calls mount the same minimal set as strict ones (recheck-security-2: with the hub interpreter
installed under `~/.local` a loopback child read its `share/` and `etc/`), and a `cmd[0]` under a home
directory or in a directory a non-root user can change is refused there too (`program-not-visible`).
Legacy calls still mount the whole prefix of `cmd[0]` and of the hub's interpreter, but a `cmd[0]`
prefix under a home directory or in a directory a non-root user can change is not mounted there
either (the program then exits 127). Tests: `tests/test_isolation_fixes_mounts.py`,
`tests/test_sec_fixes_3_loopback.py`.

**Limit: only `cmd[0]` is resolved on the host (recheck item 4).** Everything else the child
executes is resolved inside the sandbox, where `/etc` and programs outside the system directories
are hidden. That covers programs the child starts itself (`sh -c ...`, make recipes, npm scripts),
the `#!` interpreter of a script, and every link that passes through `/etc/alternatives`. Measured
in a strict run on this host (`sh` as `cmd[0]` unless noted):

| what the child runs | resolves to | result |
|---|---|---|
| `cc`, `gcc` | `/usr/bin/cc -> /etc/alternatives/cc`, `/usr/bin/gcc -> /etc/alternatives/gcc` | `not found`, 127 |
| `/usr/bin/python3` | `/etc/alternatives/python3` | `not found`, 127 |
| `node` | `/usr/local/bin/node -> /opt/node22/bin/node` (not mounted unless `node` is `cmd[0]`) | `not found`, 127 |
| a workspace script with `#!/usr/bin/python3` as `cmd[0]` | the same alternatives link | `cannot execute: No such file or directory`, 127 |
| `npm` as `cmd[0]` (`npm-cli.js`, `#!/usr/bin/env node`) | `node` through `PATH` | `/usr/bin/env: 'node': No such file or directory`, 127 |
| `python3` (via `PATH`), `#!/usr/bin/env python3`, `#!/bin/sh`, `make --version` | real files inside `/usr` | run |

So `workspace-run -- make` or `-- npm test` cannot build with tools reached this way. Name the
program itself as `cmd[0]` (`python3`, `node`, `cc` and `/usr/bin/python3` work there, because the
governor executes the host-resolved file), or use interpreters whose path is a real file or a link
chain that stays inside `/usr`, `/bin` and `/lib*`. This is not fixed by mounting `/etc` or `/usr`
wholesale, which would undo the strict profile; a declared list of extra programs, resolved and
mounted like `cmd[0]`, would be the way to lift it and is not implemented. `isolation_report()`
lists this limit under `not_enforced`.

## 8. Threat model

Actors: an agent that requests engine actions (it may be confused or adversarial), code that
the agent wrote and asks to run, and payload text that may carry instructions or credentials.
Assets: the owner's repositories and accounts, the host and other sessions on it, credentials
in the environment and on disk, and the integrity of the audit trail.

| threat | control |
|---|---|
| an agent calls an engine/action it was not granted, or a more dangerous class | `check` steps 4–5 |
| a stale grant is replayed | expiry, step 3 |
| a remote write or production action without the owner | gated approval with a token digest, step 6 |
| writes escape the workspace by `..`, absolute paths or symlinks | realpath containment, §4, and the mount sandbox for executed code |
| a credential is passed in a payload or ends up in a log | `check_payload`; `audit` writes digests and redacts |
| the audit trail is edited after the fact | hash chain + `verify_audit` |
| executed code reads host secrets, writes host files, reaches the network, signals or ptraces host processes, or regains privileges | full-tier sandbox, §7 |
| executed code exhausts CPU/time/memory/disk | cage limits + timeout + process-group kill |

## 9. Non-guarantees (honest limits)

- **Process count is not capped.** The full sandbox maps the caller's uid. As root that is kuid 0,
  which the kernel exempts from RLIMIT_NPROC. A fork bomb is bounded only by the timeout, the
  memory limit per process and the pid-namespace teardown. `test_known_limitation_process_count_is_not_capped`
  records this. A cgroup `pids.max` would close it. It is not attempted here.
- **Legacy (non-strict) calls can connect to visible unix sockets.** A socket inside
  `allowed_paths` or `read_paths` is reachable even on a read-only bind; strict calls deny
  `socket` and refuse special files in their scope. Do not expose directories that hold daemon sockets.
- **`network=True` (legacy calls only) is the host network**, including loopback services and abstract sockets.
- **System directories are readable.** `/usr`, `/bin`, `/sbin`, `/lib*` in every profile; legacy
  calls without `loopback` also see `/etc`, which may hold host configuration (and, for a root
  caller, root-owned files such as `/etc/shadow`, because the sandbox's uid 0 maps to the caller).
  Credentials in `/root`, `/home` and `/tmp` are not visible.
- **Seccomp is narrow.** Strict profiles deny `socket` and `io_uring_setup`; every other run without
  network has only the socket family filter (above). Otherwise calls reach the kernel's whole system-call
  surface; kernel bugs are out of scope.
- **A descriptor in flight is not counted by the disk cap.** A run can open a file, fill it, unlink it and
  send its descriptor over a unix socket pair (SCM_RIGHTS) without receiving it; no `/proc` entry shows that
  reference (measured: 4 x 3 MiB held this way in a strict run against an 8 MiB cap, `limit` `None`). Each such
  file is bounded by RLIMIT_FSIZE (`min(file_mb, disk_mb)`), and in the full tier the kernel limits a user's
  descriptors in flight to RLIMIT_NOFILE (`nofile`; measured: with `nofile=64` the 65th fails with
  ETOOMANYREFS), so at most `nofile x min(file_mb, disk_mb)` beyond the
  cap; a root caller on the plain tier has no such kernel limit. A quota or a private filesystem for the
  writable paths would close it; neither is attempted here.
- **The loopback profile's writable paths are the caller's choice.** A `.git` pointer inside a
  writable workspace stays writable there (measured: `git_pointer_write` not-enforced for that
  launcher); `detectors.Sandbox` keeps the target directory read-only for this reason.
- **The process-only mode of `detectors.Sandbox` and `layers._run` is not a boundary.** It keeps
  the exact environment, the Python socket guard, timeouts, the output bound and (in
  `detectors.Sandbox`) the sweep of marked processes; files, network and processes of the host
  are reachable, and the evidence records them as not-enforced.
- **Path checks are point-in-time.** `check` resolves paths when called. An engine that later
  opens a path must still do so inside the sandbox (or re-check), or a swapped symlink can win the race.
- **`check` trusts `action_spec`** to come from the engine registry.
- **`cmd` is visible on the host.** Arguments appear in `/proc/<pid>/cmdline` of the launcher;
  pass credentials (when unavoidable) by `env_allow`, never in `cmd`.
- **The secret scanner is a pattern filter, not proof.** Unknown credential formats, or
  credentials split or encoded, pass.
- **The plain tier has no filesystem isolation** and says so (`fs_isolated: False`).
- **Audit integrity is tamper-evident, not tamper-proof.** Someone who can write the state
  directory can rewrite the whole chain. Anchor the latest `record_sha256` elsewhere if that matters.

## 10. Evidence

`python3 scripts/isolation_evidence.py --out docs/evidence/gaie-20-layers/isolation.json`
rewrites the evidence from a fresh measurement (`measured: true`, `simulated: false`). The file
is `isolation_report()` (the base namespace probe; `python3 -m engineering_os.governor` prints
that part alone) plus the isolation property matrix: every launcher above runs one fixed probe
program as a real child, and each property (write outside, read a planted file, `/etc/passwd`,
the caller's home, an ambient variable, AF_INET to the host's loopback and address, AF_INET6,
an outside AF_UNIX socket, `.git` pointer write, host pid visibility, capabilities, a child, a
`setsid` descendant) is recorded as `enforced`, `not-enforced`, `refused` or `not-available`
with what was observed. The refusal rows force the probe to the plain tier inside the generator.
The file states the host it was measured on (kernel, uid, IPv6, libseccomp, user-namespace
sysctls); it is not re-asserted on other hosts. It holds no host name, user or path.
`sources` holds function-level digests of the measured code; `tests/test_isolation_enforcement.py`
fails when that code changes without a regeneration, and on a matching host compares a live
measurement with the file. `--require-full` exits 2 unless the full tier is built (for CI).

Positive enforcement has been measured only on hosts like the one in the file (full tier, as
root and, for the governor, as uid 65534). In GitHub CI the tier was plain, so the positive
tests skipped or took their refusal branch; a CI job that enables user namespaces and runs with
`GAIE_REQUIRE_FULL_SANDBOX=1` fails instead. The governor makes no model calls: everything above
is deterministic code.
