#!/usr/bin/env bash
# Makes the empty databases of databases.txt, one after the other. It stops at the first that goes wrong, and never touches one that exists.
#
#   ADMIN_URL=... HOST=... move/new-databases.sh FOLDER [DATABASE...]
#
# FOLDER/DATABASE/old.language comes from the rehearsal (copy-postgres.sh take). It says how the old database sorts. Without a name: all of the list.
#   LIST=FILE                  another list in the same form, for Briefcase
#   ROOT=/silicon/production   the addresses are stored under ROOT/APP/NAME
#   PRACTICE=yes               for a rehearsal, see empty-databases.sh
set -euo pipefail; here="$(cd "$(dirname "$0")" && pwd)"; folder="${1:?folder with the results of the rehearsal}"; shift
list="${LIST:-$here/databases.txt}"; lines=$(grep -vE '^[[:space:]]*(#|$)' "$list")
[ $# -gt 0 ] || set -- $(awk '{print $1}' <<< "$lines")
plan=(); for db in "$@"; do   # first look at everything, then make the first one
  line=$(awk -v db="$db" '$1 == db' <<< "$lines"); [ "$(grep -c . <<< "$line")" = 1 ] || { echo "STOPPED: $db is not exactly once in $list. Nothing was made."; exit 2; }
  read -r _ _ settings _ <<< "$line"
  [ "$settings" = "sorted=own" ] || [ -s "$folder/$db/old.language" ] || { echo "STOPPED: $folder/$db/old.language is missing. Nothing was made."; exit 2; }
  [[ "$settings" =~ ^(-|sorted=own|[A-Z_]+=[a-z0-9_]+(,[A-Z_]+=[a-z0-9_]+)*)$ ]] || { echo "STOPPED: $db: \"$settings\" is not a setting. Nothing was made."; exit 2; }
  plan+=("$line")
done
for line in "${plan[@]}"; do
  read -r db app settings users <<< "$line"; like="$folder/$db/old.language"; more=()
  case "$settings" in -) ;; sorted=own) like=- ;; *) IFS=, read -ra more <<< "$settings" ;; esac
  env SECRETS="${ROOT:-/silicon/production}/$app" ${more[@]+"${more[@]}"} "$here/new-database.sh" "$db" "$like" $users < /dev/null
done
echo "All ${#plan[@]} databases are there, and empty."
