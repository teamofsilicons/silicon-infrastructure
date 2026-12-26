#!/usr/bin/env bash
# Puts what went wrong into a short error note on GitHub, so that it can be read without the whole log:
#   .github/scripts/note.sh NAME LOGFILE        Outside GitHub it does nothing.
[ -n "${GITHUB_ACTIONS:-}" ] || exit 0
text="$(grep -aE 'BAD|FAIL|[Ee]rror|ERROR|invalid|Traceback|refused|denied|not found|No such' "$2" | grep -avE '0 (errors|invalid)|Invalid: 0|Errors: 0' | cut -c1-260 | head -12)"
[ -n "$text" ] || text="$(tail -12 "$2" | cut -c1-260)"
text="${text:0:1400}"; text="${text//'%'/%25}"; text="${text//$'\r'/}"; text="${text//$'\n'/%0A}"
echo "::error::$1: $text"
