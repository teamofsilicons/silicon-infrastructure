#!/usr/bin/env bash
# For other scripts: again COMMAND... runs it up to three times, but only if its output says that a list of Kubernetes' rules could not be downloaded.
# Our many runs share GitHub's limit for downloads. A real mistake is reported at once.
again() {
  local wait output code
  for wait in 20 60 0; do
    output=$("$@" 2>&1); code=$?
    if [ "$code" = 0 ] || [ "$wait" = 0 ] || ! grep -q 'failed downloading schema' <<< "$output"; then printf '%s\n' "$output"; return "$code"; fi
    sleep "$wait"
  done
}
