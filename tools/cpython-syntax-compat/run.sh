#!/bin/sh
# SPDX-License-Identifier: MIT
set -eu

directory=$(/usr/bin/readlink -f -- "$(/usr/bin/dirname -- "$0")")
exec /usr/bin/timeout --kill-after=1s 5s \
  /usr/bin/bwrap --unshare-net --unshare-pid --unshare-ipc --unshare-uts \
  --new-session --die-with-parent --clearenv \
  --ro-bind /usr/bin/python3.13 /usr/bin/python3.13 \
  --ro-bind /usr/lib/python3.13 /usr/lib/python3.13 \
  --ro-bind /usr/lib/x86_64-linux-gnu /usr/lib/x86_64-linux-gnu \
  --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --symlink ../lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 /usr/lib64/ld-linux-x86-64.so.2 \
  --ro-bind "$directory/check.py" /checker/check.py \
  --ro-bind "$directory/runtime-lock.json" /checker/runtime-lock.json \
  --setenv LANG C.UTF-8 --setenv HOME /nonexistent \
  --chdir /checker -- /usr/bin/python3.13 -I -S -B -X pycache_prefix=/empty-bytecode \
  /checker/check.py "$@"
