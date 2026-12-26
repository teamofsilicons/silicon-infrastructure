#!/usr/bin/env bash
# The last copies of all apps, from one and the same pause. First it makes sure that nobody is connected to any old database, then it copies all.
#
#   move/all.sh LIST FOLDER             everything, from a place that reaches the old databases and the new ones
#
# Or in parts, when no place reaches both. FOLDER then travels from the old side to the new side:
#   move/all.sh connected LIST          old side: is anybody still connected? Go on only when it is nobody, for every database
#   move/all.sh take LIST FOLDER        old side: every database into FOLDER/NAME
#   move/all.sh put LIST FOLDER         new side: first looks whether every copy is finished and undamaged, then puts in and compares all of them
#   move/all.sh still LIST FOLDER       old side: did anybody write since then?
#
# LIST: one line for each database: its name as in databases.txt, a file with the old address, a file with the new address, and settings for
# copy-postgres.sh. A side that doesn't have the other address says "-". For example
#   hook  /private/hook.old  /private/hook.new  RIGHTS=keep
# The list and the files are private and never go into a repo.
#   PRACTICE=yes   the old programs keep running
#   ONLY=core      this is the first wave of the move: Accounts, Contacts, Interfaces, Organizations and Payments must be in the list
#   ONLY=others    this is the second wave: all others must be in the list
#   SOME=yes       the list holds only some of the databases. Without one of these words nothing is put in as long as one is missing
set -euo pipefail; here="$(cd "$(dirname "$0")" && pwd)"; do=all; case "${1:-}" in connected|take|put|still) do="$1"; shift;; esac
list="${1:?the list is missing}"; began=$SECONDS; bad=0; . "$here/facts.sh"
lines() { grep -vE '^[[:space:]]*(#|$)' "$list"; }; many=$(lines | wc -l | tr -d ' ')
[ "$do" = connected ] || { out="${2:?the folder is missing}"; mkdir -p "$out"; }

everything_named() { # an app whose data was forgotten would start with an empty database, and nobody would see an error
  local missing core='^(accounts|contacts|interfaces|organizations|payments)$' wave; [ "${SOME:-}" != yes ] || return 0
  case "${ONLY:-}" in "") wave=(cat);; core) wave=(grep -E "$core");; others) wave=(grep -vE "$core");; *) echo "STOPPED: ONLY is core or others."; exit 2;; esac
  missing=$(comm -23 <({ echo briefcase; awk '!/^#/ && NF && $3 != "sorted=own" {print $1}' "$here/databases.txt"; } | "${wave[@]}" | sort) <(lines | awk '{print $1}' | sort) | xargs)
  [ -z "$missing" ] || { echo "STOPPED: not in the list: $missing. Nothing was done. If that is right, say SOME=yes."; exit 2; }
}
connected_all() {
  local name old n; while read -r name old _; do
    n=$(connected "$(cat "$old")" < /dev/null) || n="no answer, so perhaps"
    [ "$n" = 0 ] || { bad=1; echo "$name: $n programs are still connected"; }
  done < <(lines)
  [ "$bad" = 0 ] || { echo "STOPPED: nothing was copied. All apps must stop first."; exit 2; }
}
whole_all() {
  local name; while read -r name _; do "$here/copy-postgres.sh" whole "$out/$name" > "$out/$name.whole.txt" 2>&1 < /dev/null || { bad=1; echo "$name: $(tail -1 "$out/$name.whole.txt")"; }; done < <(lines)
  [ "$bad" = 0 ] || { echo "STOPPED: not every copy is complete. Nothing was written to the new databases."; exit 2; }
}
half() { # half take|put|still: every database, at most three at the same time
  local do="$1" name old new more
  while read -r name old new more; do
    while [ "$(jobs -rp | wc -l)" -ge 3 ]; do sleep 0.3; done
    rm -f "$out/$name.$do.result"
    ( if [ "$do" = put ]; then NEW_URL="$(cat "$new")"; else OLD_URL="$(cat "$old")"; fi; export NEW_URL OLD_URL
      env $more "$here/copy-postgres.sh" "$do" "$out/$name" > "$out/$name.$do.txt" 2>&1 < /dev/null && r=ok || r=FAILED
      printf '%-14s %-5s %-6s %s\n' "$name" "$do" "$r" "$(tail -1 "$out/$name.$do.txt")"; echo "$r" > "$out/$name.$do.result" ) &
  done < <(lines); wait
  while read -r name _; do [ "$(cat "$out/$name.$do.result" 2>/dev/null)" = ok ] || bad=1; done < <(lines)
}
took() { echo "$((SECONDS-began)) seconds."; }

case "$do" in all|put) everything_named;; esac
case "$do" in
  connected) connected_all; echo "Nobody is connected to any of these $many databases."; exit 0;;
  all) [ "${PRACTICE:-}" = yes ] || connected_all;;
  put) whole_all;;
esac
if [ "$do" = all ] || [ "$do" = take ]; then
  half take; [ "$bad" = 0 ] || { echo "STOPPED: not every old database could be read. Nothing was written to the new ones."; exit 1; }
  [ "$do" = all ] || { echo "All $many databases are taken, in $(took)"; exit 0; }
fi
if [ "$do" = all ] || [ "$do" = put ]; then half put; fi
if [ "$do" = still ] || { [ "$do" = all ] && [ "${PRACTICE:-}" != yes ]; }; then half still; fi
if [ "$do" = still ]; then [ "$bad" = 0 ] && echo "Nobody wrote to any of these $many databases since the copy." || echo "SOMEBODY WROTE, or a database didn't answer. Don't switch."; exit "$bad"; fi
[ "$bad" = 0 ] && echo "All $many databases are copied and proven, in $(took)" || echo "NOT ALL are proven. Don't switch."
[ "$do" = all ] || [ "$bad" != 0 ] || echo "Now ask the old side: all.sh still."
exit "$bad"
