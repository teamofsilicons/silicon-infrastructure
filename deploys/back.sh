#!/usr/bin/env bash
# Brings an earlier version of a backend back, from any computer with a signed-in `gh`:
#   deploys/back.sh hook             the last good version
#   deploys/back.sh hook 1a2b3c4     exactly this version
# It only asks GitHub to do it. The cluster follows within about two minutes; see DEPLOYS.md.
set -euo pipefail
repo=teamofsilicons/silicon-infrastructure
app="${1:-}" commit="${2:-}"
[[ "$app" =~ ^[a-z][a-z0-9-]{0,29}$ && "$commit" =~ ^([0-9a-f]{7,40})?$ && $# -le 2 ]] || { sed -n 2,5p "$0"; exit 2; }
gh workflow run record-release.yml --repo "$repo" --ref main -f action=back -f "app=$app" -f "commit=$commit"
echo "Asked for. Watch it with: gh run list --repo $repo --workflow record-release.yml --limit 1"
