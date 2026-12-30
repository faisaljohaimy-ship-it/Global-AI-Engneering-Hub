#!/usr/bin/env bash
# Read-only download of the exact reviewed release. No install or service changes.
set -euo pipefail
umask 022
readonly pin=c3055ab0234bc19c8510acffc8cf71811538ecfc
readonly repo=https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub.git
destination="${1:?Usage: bash tools/fetch-source.sh /absolute/new/checkout}"
[[ "$destination" == /* ]] || { echo 'Destination must be absolute.' >&2; exit 2; }
[[ ! -e "$destination" && ! -L "$destination" ]] || { echo 'Destination already exists; preserved.' >&2; exit 2; }
f1_template_dir=$(mktemp -d)
trap 'rmdir "$f1_template_dir"' EXIT
safe_git() {
  env -i PATH=/usr/bin:/bin LANG=C.UTF-8 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    GIT_NO_REPLACE_OBJECTS=1 GIT_TERMINAL_PROMPT=0 \
    git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"
}
safe_git --no-lazy-fetch --version >/dev/null || { echo 'Git must support --no-lazy-fetch (Git 2.48+ recommended).' >&2; exit 2; }
safe_git clone --template="$f1_template_dir" --no-checkout --single-branch --branch engineering-os-v0.2.3 "$repo" "$destination"
actual=$(safe_git -C "$destination" rev-parse 'engineering-os-v0.2.3^{commit}')
[[ "$actual" == "$pin" ]] || { echo 'Tag moved or source mismatch. No checkout executed.' >&2; exit 2; }
safe_git -C "$destination" checkout --detach "$pin"
echo "Downloaded pinned source: $pin. Nothing installed or started."
