# Deploying the F1 persistent runtime

These files are prepared, not applied. No host is provisioned by this repository,
and none may be without the owner's explicit approval of the host and its cost.

## What you need

- A Linux host that stays on, with Python 3.12 or later and systemd.
- A reviewed checkout of this repository at a pinned commit in `/opt/f1/hub`,
  owned by root and readable by the `f1` user.
- A system user `f1` with no login shell.

## Install

```sh
sudo useradd --system --shell /usr/sbin/nologin f1
sudo install -m 0644 deploy/f1-runtime/f1-runtime.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now f1-runtime
```

systemd creates `/var/lib/f1-runtime` with mode 0700 for `f1`. The runtime refuses
a state directory that is inside a Git checkout, not owned by its user or not 0700.

## Operate

```sh
sudo -u f1 python3 -m engineering_os.runtime --state-dir /var/lib/f1-runtime status
sudo -u f1 python3 -m engineering_os.runtime --state-dir /var/lib/f1-runtime status --watch 5
sudo -u f1 python3 -m engineering_os.runtime --state-dir /var/lib/f1-runtime enqueue layers.status
```

`Restart=always` restarts the supervisor after a crash and systemd starts it at
boot. The supervisor restarts its workers, and its watchdog requeues a task whose
worker died, or whose handler ran past the task's `max_run`. A second instance pointed at the same state directory waits in
standby. For a second host, the state directory must be one shared local
filesystem; the locks are not a consensus protocol.

## Proving it on the host

The 48-hour run is evidence only when it is run on the deployed host:

1. Start the service and record `status --json`. It carries the version; the SHA is
   null when Git refuses the checkout for the `f1` user (a root-owned checkout), so
   record `git -C /opt/f1/hub rev-parse HEAD` as root beside it.
2. Enqueue work at intervals and leave the service running for 48 hours.
3. During the run, kill a worker, kill the supervisor, reboot the host and drop
   the network; note the time of each.
4. Record `status --json` again. `supervisor.availability`, `outage_seconds`,
   `latency_seconds` and `recovery.mttr_seconds` are the measurements. Tasks must
   end as `done` with none `dead`.
