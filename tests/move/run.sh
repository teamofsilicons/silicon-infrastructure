#!/usr/bin/env bash
# Tests move/copy-postgres.sh and move/compare-postgres.sh with two throwaway databases in Docker. Run on Saket's Mac or on GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."; p="silicon-infra-move-$$"; old_v="${OLD_VERSION:-16}"; new_v="${NEW_VERSION:-18}"; out=.test-output/move; rm -rf "$out"; mkdir -p "$out"
cleanup() { docker rm -f "$p-old" "$p-new" "$p-run" >/dev/null 2>&1 || true; docker network rm "$p" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker network create "$p" >/dev/null
for s in old:$old_v new:$new_v; do docker run -d --rm --name "$p-${s%%:*}" --network "$p" --tmpfs /tmp -e POSTGRES_PASSWORD=test-only "postgres:${s##*:}" -c fsync=off >/dev/null & done; wait
docker run -d --rm --name "$p-run" --network "$p" -v "$PWD:/repo:ro" --tmpfs /work -w /repo -e PGPASSWORD=test-only "postgres:$new_v" sleep 600 >/dev/null
r() { docker exec -i "$p-run" "$@"; }
for h in old new; do for i in $(seq 1 60); do r pg_isready -q -h "$p-$h" -U postgres && r psql -qAt -h "$p-$h" -U postgres -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; [ "$i" = 60 ] && { echo "$h did not start"; exit 1; }; done; done
O="postgres://postgres:test-only@$p-old/app"; N="postgres://app:test-only@$p-new/app"; A="postgres://postgres:test-only@$p-new/app"
r psql -q -h "$p-old" -U postgres -c 'create database app' -c 'create role app_api'
# The new side looks like RDS: the owner of the database is no superuser.
r psql -q -h "$p-new" -U postgres -c "create role app login password 'test-only'" -c 'create role app_api' -c 'create database app owner app'
r psql -q -v ON_ERROR_STOP=1 -d "$O" < tests/move/seed.sql >/dev/null
n=0; failed=0
check() { # check NAME EXPECTED_EXIT EXPECTED_TEXT command...
  local name="$1" want="$2" text="$3" got=0; shift 3; n=$((n+1)); "$@" > "$out/$n.txt" 2>&1 || got=$?
  if [ "$got" = "$want" ] && grep -q -- "$text" "$out/$n.txt"; then echo "ok   $n $name"; else failed=1; echo "FAIL $n $name (exit $got, wanted $want)"; sed 's/^/       /' "$out/$n.txt" | tail -8; fi; }
compare() { r env OLD_URL="$O" NEW_URL="$A" move/compare-postgres.sh "/work/c$RANDOM$RANDOM"; }
copy() { r env OLD_URL="$O" NEW_URL="$N" "$@" move/copy-postgres.sh "/work/d$RANDOM$RANDOM"; }
new() { r psql -q -v ON_ERROR_STOP=1 -d "$A" -c "$1" >/dev/null; }
before=$(r bash -c "pg_dump '$O' | grep -v '^.\(un\)\?restrict' | md5sum")
check "empty new database is not called the same" 1 "DIFFERENT" compare
r psql -q -d "$O" -c 'select pg_sleep(30)' >/dev/null 2>&1 & sleeper=$!; sleep 1
check "refuses while a program is still connected" 2 "other connections" copy env
r psql -q -h "$p-old" -U postgres -c "select pg_terminate_backend(pid) from pg_stat_activity where datname='app'" >/dev/null; wait "$sleeper" 2>/dev/null || true
check "copies and compares as a normal owner, not as superuser" 0 "Copied, and both are the same" copy env
check "an owner who may not see all rows gets an error, not a wrong yes" 2 "row-level security" r env OLD_URL="$O" NEW_URL="$N" move/compare-postgres.sh /work/owner
check "old and new are the same" 0 "SAME:" compare
check "refuses to copy over existing data" 2 "not empty" copy env
damage() { new "$2"; check "notices: $1" 1 "$3" compare; new "$4"; }
damage "one changed letter" "update people set note = note || 'x' where id = 77" "public.people" "update people set note = left(note, -1) where id = 77"
damage "values swapped between two rows" "update orders set cents = case id when 5 then 18 else 15 end where id in (5,6)" "public.orders" "update orders set cents = id * 3 where id in (5,6)"
damage "a missing double" "delete from no_key where ctid = (select min(ctid) from no_key where a = 'same')" "public.no_key: 5, 4" "insert into no_key values ('same', 1)"
damage "empty text instead of nothing" "update people set name = '' where id = 7" "public.people" "update people set name = null where id = 7"
damage "a time off by a millionth of a second" "update people set joined = joined + interval '1 microsecond' where id = 9" "public.people" "update people set joined = joined - interval '1 microsecond' where id = 9"
damage "a hidden row of a protected table" "update secrets_by_owner set body = 'z' where id = 2" "secrets_by_owner" "update secrets_by_owner set body = 'y' where id = 2"
damage "a counter that is behind" "select setval('people_id_seq', 5)" "COUNTERS BEHIND" "select setval('people_id_seq', 20000)"
damage "a missing index" "drop index people_joined" "DIFFERENT STRUCTURE" "create index people_joined on people (joined)"
damage "a missing protection rule" "drop policy own on secrets_by_owner" "DIFFERENT STRUCTURE" "create policy own on secrets_by_owner to app_api using (owner = current_setting('app.owner', true))"
check "after repairing everything they are the same again" 0 "SAME:" compare
r psql -q -h "$p-new" -U postgres -c 'drop database app' -c 'drop role app_api' -c 'create database app owner app'
check "a copy that fails says so" 1 "app_api" copy env
r psql -q -h "$p-new" -U postgres -c 'drop database app' -c 'create database app owner app'
new "create function stop_it() returns event_trigger language plpgsql as \$\$ begin if tg_tag = 'CREATE TABLE' then raise exception 'no more space'; end if; end \$\$"
new "create event trigger stop_it on ddl_command_end execute function stop_it()"
check "a copy that breaks while filling says so" 1 "no more space" copy env
check "and leaves the new database empty" 0 "^0$" r psql -qAt -d "$A" -c "select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where relkind='r' and nspname !~ '^(pg_|information_schema)'"
after=$(r bash -c "pg_dump '$O' | grep -v '^.\(un\)\?restrict' | md5sum")
check "the old database did not change" 0 "yes" bash -c "[ '$before' = '$after' ] && echo yes"
[ "$failed" = 0 ] && echo "All $n checks passed (Postgres $old_v to $new_v)."; exit "$failed"
