#!/usr/bin/env bash
# Checks deploy/pod.yaml of every project, from `main` of its public repo, or from next/pods while it isn't merged yet. BRANCH=NAME: only from there.
set -uo pipefail; cd "$(dirname "$0")/.."; t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; bash deploys/pyyaml.sh 2>/dev/null || true
one() { # one APP REPO
  local app="$1" repo="$2" f="$t/$1.yaml" out
  for b in ${BRANCH:-main next/pods}; do curl -fsSL --retry 2 -m 20 -o "$f" "https://raw.githubusercontent.com/$repo/$b/deploy/pod.yaml" 2>/dev/null && break; done
  [ -s "$f" ] || { echo "$app: no deploy/pod.yaml yet"; return; }
  grep -qE "^name: *[\"']?${app}[\"']?( |$)" "$f" || echo "$app: its name in pod.yaml is \"$(sed -n 's/^name: *//p' "$f")\""
  out=$(python3 scripts/pod_values.py check "$f" 2>&1) && echo "$app: ok ($b)$( [ -z "$out" ] || echo; sed 's/^/    /' <<< "$out")" || { echo "$app: NOT OK"; sed 's/^/    /' <<< "$out"; }
}
while read -r app repo; do one "$app" "$repo" > "$t/$app.txt" & done < <(python3 -c 'import json;[print(k,v) for k,v in json.load(open("deploys/known-apps.json")).items()]'); wait
cat "$t"/*.txt
