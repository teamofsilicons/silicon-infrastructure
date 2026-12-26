#!/usr/bin/env bash
# Compares two Postgres databases, record by record. It only reads.
#
#   OLD_URL=postgres://... NEW_URL=postgres://... move/compare-postgres.sh [OUTPUT_FOLDER]
#
# It ends with 0 only when both have the same tables, the same number of rows, the same content and counters that are not behind.
# ONLY=content looks at the rows alone, ONLY=structure at everything else. copy-postgres.sh uses both.
# Tables with rules per user (row level security) can only be compared by a user who may see all rows. For anybody else it stops with an
# error; it never skips hidden rows.
# Both databases must be closed for writing while it runs, or it reports differences that are only new records.
set -euo pipefail; export LC_ALL=C
: "${OLD_URL:?OLD_URL is missing}" "${NEW_URL:?NEW_URL is missing}"
out="${1:-$(mktemp -d)}"; mkdir -p "$out"
run() { PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=0' psql -X -v ON_ERROR_STOP=1 -qAt -F $'\t' "$@"; }

# A row's fingerprint is made from the whole row as text. The sum of all fingerprints does not depend on the order of the rows,
# and a row that exists twice changes it. Settings that change how values are written as text are the same on both sides.
fingerprints() {
  run -d "$1" <<'SQL'
set timezone = 'UTC'; set datestyle = 'ISO'; set intervalstyle = 'postgres'; set extra_float_digits = 3; set bytea_output = 'hex'; set row_security = off;
select format(
  'select %L, count(*), coalesce(sum((''x'' || substr(h, 1, 15))::bit(60)::bigint::numeric), 0), coalesce(sum((''x'' || substr(h, 16, 15))::bit(60)::bigint::numeric), 0) from (select md5(row(%s)::text) h from only %I.%I t) s',
  n.nspname || '.' || c.relname,
  (select string_agg(format('t.%I', a.attname), ', ' order by a.attname) from pg_attribute a
     where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped),
  n.nspname, c.relname)
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where c.relkind = 'r' and n.nspname !~ '^pg_' and n.nspname <> 'information_schema'
  and exists (select 1 from pg_attribute a where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped)
order by n.nspname collate "C", c.relname collate "C"
\gexec
SQL
}
columns() {
  run -d "$1" -c "select table_schema, table_name, column_name, udt_name, is_nullable from information_schema.columns
    where table_schema !~ '^pg_' and table_schema <> 'information_schema' order by 1 collate \"C\", 2 collate \"C\", 3 collate \"C\""
  run -d "$1" -c "select 'constraint', conrelid::regclass::text, conname, pg_get_constraintdef(oid) from pg_constraint
    where connamespace::regnamespace::text !~ '^(pg_|information_schema)' and contype in ('p','u','f','c','x') order by 2 collate \"C\", 3 collate \"C\""
  run -d "$1" -c "select 'index', indexrelid::regclass::text, indisvalid from pg_index i join pg_class c on c.oid = i.indrelid
    where c.relnamespace::regnamespace::text !~ '^(pg_|information_schema)' order by 2 collate \"C\""
  run -d "$1" -c "select 'policy', schemaname || '.' || tablename, policyname, cmd, qual, with_check from pg_policies order by 2 collate \"C\", 3 collate \"C\""
  run -d "$1" -c "select 'trigger', tgrelid::regclass::text, tgname, tgenabled from pg_trigger where not tgisinternal order by 2 collate \"C\", 3 collate \"C\""
}
counters() {
  run -d "$1" -c "select schemaname || '.' || sequencename, coalesce(last_value, 0) from pg_sequences order by 1 collate \"C\""
}

pids=()
for side in old new; do
  url="$OLD_URL"; [ "$side" = new ] && url="$NEW_URL"
  only="${ONLY:-}"; : > "$out/$side.rows"; : > "$out/$side.shape"; : > "$out/$side.counters"
  { [ "$only" = structure ] || fingerprints "$url" > "$out/$side.rows"; [ "$only" = content ] || { columns "$url" > "$out/$side.shape"; counters "$url" > "$out/$side.counters"; }; } &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p" || { echo "FAILED: one of the databases could not be read"; exit 2; }; done

bad=0
tables=$(wc -l < "$out/old.rows" | tr -d ' '); rows=$(awk -F'\t' '{s+=$2} END{print s+0}' "$out/old.rows")
[ "$tables" -gt 0 ] || [ "${ONLY:-}" = structure ] || { echo "FAILED: the old database has no tables. Is the address right?"; exit 2; }
if ! diff "$out/old.rows" "$out/new.rows" > "$out/rows.diff"; then
  bad=1; echo "DIFFERENT CONTENT in these tables (old rows, new rows):"
  join -t $'\t' -a1 -a2 -e missing -o 0,1.2,2.2,1.3,2.3,1.4,2.4 "$out/old.rows" "$out/new.rows" | awk -F'\t' '$2!=$3||$4!=$5||$6!=$7{print "  " $1 ": " $2 ", " $3}'
fi
if ! diff "$out/old.shape" "$out/new.shape" > "$out/shape.diff"; then bad=1; echo "DIFFERENT STRUCTURE, see $out/shape.diff"; fi
behind=$(join -t $'\t' -a1 -e missing -o 0,1.2,2.2 "$out/old.counters" "$out/new.counters" | awk -F'\t' '$3=="missing"||$3+0<$2+0{print "  " $1 ": " $2 ", " $3}')
if [ -n "$behind" ]; then bad=1; echo "COUNTERS BEHIND (old, new). New records would get numbers that are already used:"; echo "$behind"; fi
if [ "$bad" = 0 ]; then case "${ONLY:-}" in
  content) echo "SAME CONTENT: $tables tables, $rows rows.";; structure) echo "SAME STRUCTURE, and no counter is behind.";;
  *) echo "SAME: $tables tables, $rows rows, structure and counters agree.";; esac; fi
exit "$bad"
