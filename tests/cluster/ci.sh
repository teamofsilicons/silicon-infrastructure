#!/usr/bin/env bash
# One round on a fresh computer (GitHub): starts the cluster, builds the images beside it, and tests.
#   tests/cluster/ci.sh GROUP...      groups of tests/cluster/test.py
set -uo pipefail; cd "$(dirname "$0")/../.."; out=.test-output/chart; mkdir -p "$out"
tests/cluster/test.py build > "$out/build.txt" 2>&1 & building=$!
PARTS="${PARTS-s3}" tests/cluster/up.sh > "$out/up.txt" 2>&1; up=$?; cat "$out/up.txt"
wait "$building"; built=$?; cat "$out/build.txt"
[ "$up" = 0 ] || { docker logs --tail 15 silicon-infra-chart-server >> "$out/up.txt" 2>&1; tail -15 "$out/up.txt"; .github/scripts/note.sh "the cluster" "$out/up.txt"; }
[ "$built" = 0 ] || .github/scripts/note.sh "the sample image" "$out/build.txt"
[ "$up$built" = 00 ] && tests/cluster/test.py "$@"
