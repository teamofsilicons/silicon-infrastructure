#!/usr/bin/env bash
# After the rehearsal of a move: the new databases become empty again, with the same users and addresses, and wait for the real data.
#
#   ADMIN_URL=... move/empty-databases.sh [DATABASE...]      without a name: all that hold only practice
#   PRACTICE=yes                                             they stay marked, for one more rehearsal
#
# It touches only databases with the practice mark, so it can never throw away real data. The mark is a comment on the database. It comes from
# new-database.sh with PRACTICE=yes, and from copy-postgres.sh when it puts in a practice copy. A real copy is never put into a marked database.
# All apps must be paused: while a program is connected, this stops.
set -euo pipefail; export LC_ALL=C; : "${ADMIN_URL:?}"; . "$(cd "$(dirname "$0")" && pwd)/facts.sh"
admin() { psql -X -v ON_ERROR_STOP=1 -qAt -F ' ' -d "$ADMIN_URL" "$@"; }
marked=$(admin -c "select datname from pg_database where shobj_description(oid, 'pg_database') = '$PRACTICE_MARK' order by 1")
[ $# -gt 0 ] || set -- $marked
for db in "$@"; do grep -qx -- "$db" <<< "$marked" || { echo "STOPPED: $db has no practice mark, so it may hold real data. Nothing was changed."; exit 2; }; done
for db in "$@"; do
  read -r owner letters collate ctype < <(admin -c "select pg_get_userbyid(datdba), pg_encoding_to_char(encoding), datcollate, datctype from pg_database where datname = '$db'")
  users=$(admin -c "select distinct pg_get_userbyid(grantee) from pg_database, aclexplode(datacl) where datname = '$db' and privilege_type = 'CONNECT' and grantee <> 0 order by 1")
  admin -c "set role $owner" -c "drop database $db"
  admin -c "create database $db owner $owner template template0 encoding '$letters' lc_collate '$collate' lc_ctype '$ctype'"
  admin -c "set role $owner" -c "revoke all on database $db from public"
  for u in $users; do admin -c "set role $owner" -c "grant connect on database $db to $u"; done
  [ "${PRACTICE:-}" != yes ] || admin -c "set role $owner" -c "comment on database $db is '$PRACTICE_MARK'"
  echo "$db is empty again"
done
echo "Done: $# databases"
