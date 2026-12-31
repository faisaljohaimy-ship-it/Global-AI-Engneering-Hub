#!/usr/bin/env bash
# Run as f1 on the authorized host: sudo -u f1 bash /opt/f1/ops/tools/f1ctl.sh ...
set -euo pipefail
umask 077
readonly source=/opt/f1/hub
readonly ops=/opt/f1/ops
readonly state=/var/lib/f1-runtime
readonly evidence=/var/lib/f1-evidence
cd "$source"
/usr/bin/python3 -s -B "$ops/tools/source_guard.py" --source "$source" >/dev/null
case "${1:-status}" in
  status) shift || true; exec /usr/bin/python3 -s -B -m engineering_os.runtime --state-dir "$state" status "$@" ;;
  enqueue-noop) shift; exec /usr/bin/python3 -s -B -m engineering_os.runtime --state-dir "$state" enqueue noop "$@" ;;
  snapshot) exec /usr/bin/python3 -s -B "$ops/tools/f1ops.py" snapshot --source "$source" --state-dir "$state" --output "$evidence/status.json" ;;
  dashboard) exec /usr/bin/python3 -s -B "$ops/tools/f1ops.py" dashboard --snapshot "$evidence/status.json" --output "$evidence/dashboard.html" ;;
  backup)
    backup_dir="$evidence/backups/$(date -u +%Y%m%dT%H%M%SZ)"
    mkdir -p -m 0700 "$evidence/backups"
    exec /usr/bin/python3 -s -B "$ops/tools/f1ops.py" backup --source "$source" --state-dir "$state" --output "$backup_dir" ;;
  soak-report) exec /usr/bin/python3 -s -B "$ops/tools/soak.py" summarize --evidence-dir "$evidence/soak" ;;
  *) echo 'Commands: status [--json|--watch 5], enqueue-noop [--id ID], snapshot, dashboard, backup, soak-report' >&2; exit 2 ;;
esac
