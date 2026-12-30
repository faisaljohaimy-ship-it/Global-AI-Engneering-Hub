# F1 0.2.3 always-on operations kit

Standalone kit version **1.0.0**, pinned to upstream commit
`c3055ab0234bc19c8510acffc8cf71811538ecfc`, tag `engineering-os-v0.2.3`.
This is an operations deliverable, not a new upstream release.

## Build the downloadable package

This directory contains public-safe package source. Generate the manifest and
ZIP before following the extracted-package installation commands:

```bash
python3 -B tools/build-zip.py --output-dir /tmp/f1-operations-kit-artifact
```

The output directory must be new and outside this source tree. The builder emits
`F1_Always_On_0.2.3.zip`, its `.sha256` sidecar, `MANIFEST.sha256`, and
`PUBLICATION.json`. It packages only `PACKAGING_FILES.txt`, fixes ZIP timestamps
and permissions, and uses uncompressed entries so identical source and metadata
produce identical bytes without a zlib-version dependency. No live state, raw
host logs, credentials or cache discovery is included. New distributable files
must be reviewed and explicitly added to the packaging list.

CI records its actual checkout with `--source-sha`; candidate builds separately
record the real PR head using `--pr-head`, since the checkout can be a synthetic
merge commit. A `main` artifact means a build from that branch, not success of
every parallel workflow, a new runtime release or host acceptance. The workflow
keeps downloadable Actions artifacts for **30 days**; that retention is separate
from any release asset explicitly published later. Runtime pinning remains at
0.2.3 regardless of the publication commit.


The actual upstream unit is native systemd with two Python workers, local
SQLite/WAL, `PrivateNetwork=true`, and `RestrictAddressFamilies=AF_UNIX`.
It calls no model/provider. It is a single-host service, not multi-host HA.

## Status of evidence

- Upstream targeted runtime suite: 27/27 passed, including real process kills.
- Original kit targeted suite: 36/36 passed during preparation (install/source, backup/restore/dashboard, sampler). This historical count predates the ZIP builder tests; current CI reports its own exact-commit count separately.
- Six systemd units passed offline syntax/dependency verification.
- Actual short local sampler run: six samples in about 3.100 seconds, two workers
  reported in every sample, five synthetic probes done, no dead/pending probes.
- No systemd service was installed or executed in this workspace. No VM purchase,
  provider spend, external deployment, reboot/network-loss drill, or 48-hour run occurred.

See the historical public summary `evidence/LOCAL_VALIDATION.json` and `docs/REVIEW_REPORT_AR.md`; raw host records are not included in this source copy. The current main inspected during
review has VERSION 0.2.5, but runtime.py and the two deploy/f1-runtime files are
unchanged versus 0.2.3. No automatic upgrade is made.

## Host prerequisites

Linux/systemd; `/usr/bin/python3` 3.12+; Git supporting `--no-lazy-fetch` (2.48+
recommended); local ext4/xfs/btrfs/zfs storage. A 2-vCPU/4-GB VM is a sizing
starting point, not a measured minimum. The existing unit limits the service
group to 2 GB. No Docker or third-party Python dependency is required.

## Commands on an already authorized host

```bash
sha256sum -c MANIFEST.sha256
sudo bash tools/fetch-source.sh /opt/f1/hub
sudo /usr/bin/python3 -B tools/install.py --source /opt/f1/hub
sudo /usr/bin/python3 -B tools/install.py --source /opt/f1/hub --apply --start
sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh status --json
```

Default install is a plan. `--stage-dir NEW_DIR` writes a staging layout only.
`--apply` installs files; `--start` additionally starts runtime and snapshot timer.
Existing installations, units, or nonempty state are preserved and refused.
The installer neither downloads packages nor contacts cloud providers. Source
download is the separate, pinned `fetch-source.sh` operation.

After verifying the service, start `f1-soak.service` explicitly. It resumes the
same evidence folder across reboots and terminates collection after the requested
real duration. Sampling completion NEVER automatically grants host acceptance.

The optional `f1-backup.timer` creates at most seven scheduled backup slots. It
refuses further backups at capacity without deleting data; arrange authorized
archival and capacity maintenance. This is bounded admission, not automatic rotation.

The HTML dashboard displays an offline exported snapshot and imports newer JSON.
It has no network listener. Runtime snapshot collection itself uses upstream
status, which can update SQLite metadata; stop all collectors before activating
restored state. `f1ops.py restore` only writes to a nonexistent destination.

The complete Arabic installation/recovery and drill instructions are in `docs/`.
English backup tool details are in `docs/OPERATIONS_EN.md`. A ready Arabic operator
prompt is in `prompts/EXECUTION_PROMPT_AR.md`.

Run local checks without host installation:

```bash
bash tools/check-local.sh /absolute/path/to/pinned/checkout
```

No Context7 tests or configuration changes are included. Source and result hashes
provide integrity/traceability, not independent third-party attestation.
