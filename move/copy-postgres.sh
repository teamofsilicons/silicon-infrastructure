#!/usr/bin/env bash
# Copies one Postgres database into an EMPTY one and proves that both are the same. It never writes to the old one and never overwrites anything.
#
#   OLD_URL=postgres://... NEW_URL=postgres://... move/copy-postgres.sh FOLDER_FOR_THE_DUMP
#
# The old program must be stopped first, or the last records are missing.
# OLD_URL signs in as a user who may see everything. NEW_URL signs in as the owner of the new database. Users that the old rules name must
# exist there already.
# When it stops with an error, nothing is lost: make a new empty database and start again.
set -euo pipefail; export LC_ALL=C
: "${OLD_URL:?OLD_URL is missing}" "${NEW_URL:?NEW_URL is missing}"
dir="${1:?folder for the dump is missing}"; mkdir -p "$dir"; chmod 700 "$dir"
dump="$dir/dump"; [ -e "$dump" ] && { echo "$dump exists already. Choose a new folder."; exit 2; }
q="select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r','p','v','m','S') and n.nspname !~ '^pg_' and n.nspname <> 'information_schema'
   and not exists (select 1 from pg_depend d where d.objid = c.oid and d.deptype = 'e')"
found=$(psql -X -v ON_ERROR_STOP=1 -qAt -d "$NEW_URL" -c "$q")
[ "$found" = 0 ] || { echo "STOPPED: the new database is not empty ($found objects). Nothing was changed."; exit 2; }
others=$(psql -X -v ON_ERROR_STOP=1 -qAt -d "$OLD_URL" -c "select count(*) from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid() and backend_type = 'client backend'")
[ "$others" = 0 ] || [ "${ALLOW_CONNECTIONS:-}" = yes ] || {
  echo "STOPPED: $others other connections to the old database. Stop its program first. (ALLOW_CONNECTIONS=yes only for a rehearsal.)"; exit 2; }
PGOPTIONS='-c default_transaction_read_only=on -c row_security=off' pg_dump --format=directory --jobs="${JOBS:-4}" --no-owner --file="$dump" "$OLD_URL"
here="$(cd "$(dirname "$0")" && pwd)"
restore() { pg_restore --no-owner --exit-on-error --single-transaction --dbname="$NEW_URL" "$@" "$dump"; }
# First the tables and rows, then the comparison, then indexes and protection rules. In this order, because on RDS nobody may see all rows
# of a protected table once its rules are on.
restore --section=pre-data --section=data
ONLY=content "$here/compare-postgres.sh" "$dir/compare-content"
restore --section=post-data
ONLY=structure "$here/compare-postgres.sh" "$dir/compare-structure"
psql -X -v ON_ERROR_STOP=1 -q -d "$NEW_URL" -c 'analyze'
echo "Copied, and both are the same."
