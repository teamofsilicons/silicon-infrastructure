#!/usr/bin/env bash
# Looks for things that must never be in this repo: account numbers, addresses, keys, names of live servers, mail addresses. It prints places, not values.
#   tests/no-secrets.sh [COMMIT RANGE]     without a range: the files as they are now; with one: everything those commits ever added
set -uo pipefail; places=-3; [ -z "${1:-}" ] || places=''; cd "$(dirname "$0")/.."; bad=0
text() { if [ -n "${1:-}" ]; then git log -p --no-color --format='commit %h' "$1"; else git ls-files -z --cached --others --exclude-standard | xargs -0 grep -InH '' 2>/dev/null; fi; }
all=$(mktemp); trap 'rm -f "$all"' EXIT; text "${1:-}" | grep -vE '(Cargo|\.terraform)\.lock|no-secrets.sh:|^.?look "|"checksum"|checksum = ' > "$all"
look() { local hits; hits=$(grep -nE -- "$2" "$all" | grep -vE -- "${3:-^$}" | cut -d: -f1$places | head -5); [ -z "$hits" ] || { bad=1; echo "FOUND $1:"; echo "$hits" | sed 's/^/  /'; }; }
look "an AWS account number" '(^|[^0-9A-Za-z.])[0-9]{12}([^0-9A-Za-z]|$)' '123456789012|0{12}|1{12}'
look "an AWS key" '(AKIA|ASIA)[0-9A-Z]{16}'
look "a private key or token" 'BEGIN [A-Z ]*PRIVATE KEY-----.{20}|gh[pousr]_[0-9A-Za-z]{30}|github_pat_|(sk|rzp)_live_[0-9A-Za-z]{6}|xox[bp]-|eyJhbGciOi[0-9A-Za-z_-]{20}'
look "the id of a live thing" '(^|[^a-z])(i|vpc|subnet|sg|eipalloc|ami|vol|snap)-[0-9a-f]{8,17}([^0-9a-z]|$)' '0123456789abcdef|0{8}'
look "the address of a live server" '[a-z0-9-]+\.[a-z0-9]+\.[a-z]{2}-[a-z]+-[0-9]\.(rds|elb)\.amazonaws\.com|ec2-[0-9-]+\.compute' 'example'
look "a public IP address" '(^|[^0-9.v])([1-9][0-9]?|1[0-9]{2}|2[01][0-9]|22[0-3])\.([0-9]{1,3}\.){2}[0-9]{1,3}([^0-9.]|$)' '(^|[^0-9.])(10\.|127\.|169\.254\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.|100\.64\.|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.|1\.1\.1\.1|11\.77\.)'
look "a mail address" '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.(com|ai|org|net|in|io)([^A-Za-z]|$)' '@(example|test)|noreply@|git@github|actions/|@sha256|users\.noreply'
look "a sign-in inside an address" 'postgres(ql)?://[^:/ ]+:[^@$ ]{6,}@' 'test-only|example|password@|PASSWORD|%s'
[ "$bad" = 0 ] && echo "nothing private found"; exit "$bad"
