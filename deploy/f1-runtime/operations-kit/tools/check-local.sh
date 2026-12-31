#!/usr/bin/env bash
# Focused checks only. No systemd activation, paid provider, or source edits.
set -Eeuo pipefail
umask 077
f1_check_logs=""
f1_check_failure() {
  local f1_exit_code="$1"
  trap - ERR
  echo "Local checks failed (exit $f1_exit_code). Full logs: ${f1_check_logs:-not created}" >&2
  if [[ -n "$f1_check_logs" ]]; then
    local f1_failed_log
    for f1_failed_log in "$f1_check_logs"/*.log; do
      [[ -f "$f1_failed_log" ]] || continue
      echo "$f1_failed_log" >&2
      tail -40 "$f1_failed_log" >&2
    done
  fi
  exit "$f1_exit_code"
}
trap 'f1_check_failure "$?"' ERR
f1_kit_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
f1_checkout="${1:?Usage: bash tools/check-local.sh /absolute/pinned/checkout}"
[[ "$f1_checkout" == /* ]] || { echo 'Use an absolute checkout path.' >&2; exit 2; }
export PYTHONDONTWRITEBYTECODE=1
export F1_SOURCE="$f1_checkout"
python3 -B "$f1_kit_dir/tools/source_guard.py" --source "$f1_checkout" --checkout
f1_check_logs=$(mktemp -d /tmp/f1-local-checks.XXXXXXXX)
cd "$f1_checkout"
python3 -B -m unittest tests.test_runtime -v >"$f1_check_logs/upstream-runtime.log" 2>&1
cd "$f1_kit_dir"
python3 -B -m unittest discover -s tests -p 'test_*.py' -v >"$f1_check_logs/kit.log" 2>&1
for f1_shell_file in tools/*.sh; do
  bash -n "$f1_shell_file"
done
if command -v systemd-analyze >/dev/null 2>&1; then
  systemd-analyze verify "$f1_kit_dir"/systemd/* >"$f1_check_logs/systemd-verify.log" 2>&1
else
  echo 'NOT RUN: systemd-analyze is unavailable.' >"$f1_check_logs/systemd-verify.log"
fi
tail -5 "$f1_check_logs/upstream-runtime.log"
tail -5 "$f1_check_logs/kit.log"
echo "Local check logs: $f1_check_logs"
echo 'These checks do not establish systemd execution, a permanent host, or 48-hour continuity.'
