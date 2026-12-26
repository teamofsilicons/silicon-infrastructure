#!/usr/bin/env bash
# Runs a command on GitHub's computers with your files as they are now, also those not committed. Prints the output, ends with the command's result.
#   [ARM=yes] tests/github.sh NAME 'COMMAND'
# It uses a throwaway branch try/NAME. Minutes are limited (2,000 a month for a private repo), so put several checks into one command.
set -euo pipefail; cd "$(dirname "$0")/.."; name="${1:?}"; command="${2:?}"; repo=teamofsilicons/silicon-infrastructure
tests/no-secrets.sh
index=$(mktemp -u); trap 'rm -f "$index"' EXIT; export GIT_INDEX_FILE="$index"; git read-tree HEAD; git add -A
commit=$(git commit-tree "$(git write-tree)" -p HEAD -m "Try $name"); unset GIT_INDEX_FILE
git -c credential.helper= -c credential.helper='!gh auth git-credential' push -q -f origin "$commit:refs/heads/try/$name"
gh workflow run try.yml -R "$repo" --ref "try/$name" -f name="$name" -f command="$command" -f arm="$([ "${ARM:-}" = yes ] && echo true || echo false)" >/dev/null
for _ in $(seq 1 10); do sleep 6; id=$(gh run list -R "$repo" --workflow try.yml --commit "$commit" -L 1 --json databaseId --jq '.[0].databaseId // empty'); [ -n "$id" ] && break; done
[ -n "${id:-}" ] || { echo "GitHub did not start it"; exit 75; }
echo "https://github.com/$repo/actions/runs/$id"; state=""
# All our sessions share 5,000 questions to GitHub an hour, so ask only once every 30 seconds. An unanswered question is asked again.
for _ in $(seq 1 120); do sleep 30; state=$(gh api "repos/$repo/actions/runs/$id" --jq 'select(.status == "completed") | .conclusion' 2>/dev/null) || state=""; [ -z "$state" ] || break; done
echo "result: ${state:-no answer within an hour}"; result=1; [ "$state" != success ] || result=0
gh run view "$id" -R "$repo" --log | awk -F'\t' '$2=="Run it"{sub(/^[^ ]+ /,"",$3); print $3}' || true
exit "$result"
