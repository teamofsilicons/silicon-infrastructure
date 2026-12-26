#!/usr/bin/env bash
# One round on a fresh computer (GitHub): starts the cluster, builds the images beside it, and tests.
#   tests/cluster/ci.sh GROUP...             groups of tests/cluster/test.py
#   tests/cluster/ci.sh project APP [REF]    a real backend, from `main` of its public repository, or from next/pods while it isn't merged yet
set -uo pipefail; cd "$(dirname "$0")/../.."; out=.test-output/chart; mkdir -p "$out"
if [ "$1" = project ]; then
  app="$2"; folder="$out/$app"; rm -rf "$folder"
  repo="$(python3 -c 'import json, sys; print(json.load(open("deploys/known-apps.json"))[sys.argv[1]])' "$app")"
  get() { git -C "$folder" fetch -q --depth 1 "https://github.com/$repo" "$1" && git -C "$folder" checkout -q FETCH_HEAD && [ -e "$folder/deploy/pod.yaml" ]; }
  { git init -q "$folder" && if [ -n "${3:-}" ]; then get "$3"; else get main || get next/pods; fi && git -C "$folder" log --oneline -1; } > "$out/build.txt" 2>&1 & building=$!
  set -- project "$app" "$folder"
else
  tests/cluster/test.py build > "$out/build.txt" 2>&1 & building=$!
fi
PARTS="${PARTS-s3}" tests/cluster/up.sh > "$out/up.txt" 2>&1; up=$?; cat "$out/up.txt"
wait "$building"; built=$?; cat "$out/build.txt"
[ "$up" = 0 ] || { docker logs --tail 15 silicon-infra-chart-server >> "$out/up.txt" 2>&1; tail -15 "$out/up.txt"; .github/scripts/note.sh "the cluster" "$out/up.txt"; }
[ "$built" = 0 ] || .github/scripts/note.sh "the image or the code" "$out/build.txt"
[ "$up$built" = 00 ] && tests/cluster/test.py "$@"
