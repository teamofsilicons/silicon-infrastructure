#!/usr/bin/env bash
# Runs one command for this project on Saket's Mac, one at a time: other projects share its five places.
#   tests/remote.sh [--out PATH]... -- 'COMMAND'
set -uo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd -P)"; lock="$repo/.remote-lock"; helper="${OTHER_MAC:-$repo/../silicon-github/other-mac.sh}"
args=(); while [ "${1:-}" = "--out" ]; do args+=(--out "$2"); shift 2; done
[ "${1:-}" = "--" ] && [ -n "${2:-}" ] || { sed -n 2,3p "$0"; exit 2; }
mine=""; trap '[ -n "$mine" ] && rm -rf "$lock"' EXIT; trap 'exit 130' INT TERM HUP
for i in $(seq 1 900); do
  if mkdir "$lock" 2>/dev/null; then mine=1; echo $$ > "$lock/pid"; echo "${2:0:60}" > "$lock/what"; break; fi
  # A lock whose program is gone (this Mac restarted, the run was stopped) is taken away. A new lock gets a moment to write its number.
  owner="$(cat "$lock/pid" 2>/dev/null || true)"
  [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null && rm -rf "$lock" && continue
  [ "$i" = 1 ] && echo "waiting for our place, in use by: $(cat "$lock/what" 2>/dev/null)"
  sleep 2
done
[ -n "$mine" ] || { echo "our place was not free within 30 minutes"; exit 75; }
"$helper" ${args[@]+"${args[@]}"} "$repo" -- "$2"
