#!/usr/bin/env bash
# Tests everything in move/ with throwaway databases in Docker and made-up data. Run it on GitHub or on Saket's Mac, not on an overloaded one.
#   OLD_VERSION=16 NEW_VERSION=18 tests/move/run.sh [copy|damage|users|live]     one part, or all
# The new server looks like RDS: its main user is no superuser and may only make databases and users.
set -euo pipefail
cd "$(dirname "$0")/../.."; p="silicon-infra-move-$$"; old_v="${OLD_VERSION:-16}"; new_v="${NEW_VERSION:-18}"; part="${1:-}"; out=".test-output/move-$old_v$part"; rm -rf "$out"; mkdir -p "$out"
W=/work; OH="$p-old:5432"; NH="$p-new:5432"
cleanup() { docker rm -f "$p-old" "$p-new" "$p-run" >/dev/null 2>&1 || true; docker network rm "$p" >/dev/null 2>&1 || true; }; trap cleanup EXIT
docker network create "$p" >/dev/null
for h in "old:$old_v" "new:$new_v"; do docker run -d --name "$p-${h%%:*}" --network "$p" -e POSTGRES_PASSWORD=test-only "postgres:${h##*:}" -c fsync=off >/dev/null & done; wait
docker run -d --name "$p-run" --network "$p" -v "$PWD:/repo:ro" --tmpfs /work -w /repo "postgres:$new_v" sleep 900 >/dev/null; r() { docker exec -i "$p-run" "$@"; }
O="postgres://postgres:test-only@$OH"; A="postgres://postgres:test-only@$NH"
for u in "$O" "$A"; do for i in $(seq 1 90); do r psql -qAt -d "$u/postgres" -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; [ "$i" = 90 ] && { echo "a database did not start"; exit 1; }; done; done
r psql -q -d "$O/postgres" -c "create database app template template0 encoding 'UTF8' lc_collate 'C.UTF-8' lc_ctype 'C.UTF-8'" -c 'create role app_migrator' -c 'create role app_api' -c 'create role app_worker bypassrls'
r psql -q -d "$A/postgres" -c "create role rds_main login createdb createrole bypassrls password 'test-only'"
r psql -q -v ON_ERROR_STOP=1 -d "$O/app" < tests/move/seed.sql >/dev/null
n=0; failed=0
check() { # check NAME EXPECTED_EXIT EXPECTED_TEXT command...
  local name="$1" want="$2" text="$3" got=0; shift 3; n=$((n+1)); "$@" > "$out/$n.txt" 2>&1 || got=$?
  if [ "$got" = "$want" ] && grep -q -- "$text" "$out/$n.txt"; then echo "ok   $n $name"; else failed=1; echo "FAIL $n $name (exit $got, wanted $want)"; sed 's/^/       /' "$out/$n.txt" | tail -12; fi; }
new() { r psql -q -v ON_ERROR_STOP=1 -d "$A/app" -c "$1" >/dev/null; }
r bash -c 'printf "%s\n" "mkdir -p \"\$(dirname \"\$1\")\"; cat > \"\$1\"" > "$1/store"' _ "$W"
make() { # make DATABASE LANGUAGE_FILE [USER PREFIX]: the way it is done on the real server
  local u="${3:-app}"; r env ADMIN_URL="postgres://rds_main:test-only@$NH/postgres" HOST="$NH" SECRETS="$W/$1" STORE="bash $W/store" URL_TAIL='' SKIPS_ROW_RULES="${u}_worker" \
    move/new-database.sh "$1" "$2" "${u}_migrator=OWNER_URL" "${u}_api=API_URL" "${u}_worker=WORKER_URL"; }
copy() { # copy DATABASE FOLDER [SETTINGS...] all|take|put|still|rights
  local db="$1" dir="$W/$2"; shift 2; r env OLD_URL="$O/app" "${@:1:$#-1}" bash -c 'export NEW_URL="$(cat "$1/OWNER_URL" 2>/dev/null)"; shift; exec move/copy-postgres.sh "$@"' _ "$W/$db" "${@:$#}" "$dir"; }
as() { local f="$W/$1"; shift; r bash -c 'u="$(cat "$1")"; shift; exec psql -qAt -F " " -d "$u" "$@"' _ "$f" "$@"; } # signed in with a stored address
drop() { r psql -q -d "$A/postgres" -c "drop database if exists $1 with (force)" -c "drop role if exists ${2:-app}_migrator, ${2:-app}_api, ${2:-app}_worker" >/dev/null; r rm -rf "$W/$1"; }
print() { r bash -c "pg_dump '$O/app' | grep -vE '^.(un)?restrict' | md5sum"; }
before=$(print)
is() { [ -z "$part" ] || [ "$part" = "$1" ]; }
fresh() { drop app; r test -e $W/one/old.content || copy app one take > "$out/take.txt"; make app $W/one/old.language >/dev/null; } # an empty new database

if is copy; then echo "- making the new database"
check "takes the old database" 0 "^Taken: 11 tables" copy app one take
check "warns about numbers of the old server" 0 "column public.feed.n" cat "$out/$n.txt"
check "makes a database and its users without printing a password" 0 "Made: database app, users app_migrator app_api app_worker" make app $W/one/old.language
check "a stored address works" 0 "app_api" as app/API_URL -c "select current_user"
check "does not touch a database that exists" 2 "exists already" make app $W/one/old.language other
r psql -q -d "$A/postgres" -c 'create database wrong_sorting' -c 'create database wrong_letters template template0 encoding '"'SQL_ASCII' lc_collate 'C' lc_ctype 'C'" >/dev/null
check "refuses a database that sorts differently" 2 "sorted differently" r env NEW_URL="$A/wrong_sorting" move/copy-postgres.sh put $W/one
check "refuses another encoding" 2 "different encoding" r env NEW_URL="$A/wrong_letters" move/copy-postgres.sh put $W/one

echo "- making several at once"
r bash -c 'printf "%s\n" "# a comment" "" "one hub CONNECTIONS=7 one_migrator=OWNER_URL one_api=API_URL" "two hub sorted=own two=URL,TEST_URL" "three hub - three=URL" > "$1/list"' _ "$W"
many() { r env ADMIN_URL="postgres://rds_main:test-only@$NH/postgres" HOST="$NH" ROOT="$W/many" STORE="bash $W/store" URL_TAIL='' LIST="$W/list" move/new-databases.sh "$W" "$@"; }
check "makes nothing if one language file is missing" 2 "three/old.language is missing. Nothing was made" many
check "makes nothing for a name that is not in the list" 2 "four is not exactly once" many one four
check "makes two of the list" 0 "All 2 databases are there, and empty" many one two
check "the first user owns it, with its own number of connections" 0 "^one_migrator 7$" r psql -qAt -F ' ' -d "$A/postgres" -c "select rolname, rolconnlimit from pg_roles r join pg_database d on d.datdba = r.oid where datname = 'one'"
check "without a number: 40" 0 "^40$" r psql -qAt -d "$A/postgres" -c "select rolconnlimit from pg_roles where rolname = 'two'"
check "sorted like the old one" 0 "^same$" r psql -qAt -d "$A/postgres" -c "select case when count(distinct (datcollate, datctype, datlocprovider)) = 1 then 'same' else 'different' end from pg_database where datname in ('one', 'app')"
check "one address under two names" 0 "^two two$" r bash -c 'cmp "$1/URL" "$1/TEST_URL" && psql -qAt -F " " -d "$(cat "$1/TEST_URL")" -c "select current_user, current_database()"' _ "$W/many/hub"
check "does not touch them a second time" 2 "exists already" many one two
check "the real list is readable" 2 "accounts/old.language is missing. Nothing was made" r env ADMIN_URL=x HOST=x move/new-databases.sh "$W"

echo "- with a limit for time, and an extension"
lone() { r env ADMIN_URL="postgres://rds_main:test-only@$NH/postgres" HOST="$NH" SECRETS="$W/lone" STORE="bash $W/store" URL_TAIL='' "$@" move/new-database.sh lone - lone=URL lone_reader=READER_URL; }
check "refuses a limit that is not a number" 2 "LIMIT_SECONDS is not a number" lone LIMIT_SECONDS=60s
check "refuses an extension that the server doesn't have, before it changes anything" 2 'no extension "no_such". Nothing was changed' lone EXTENSIONS="citext no_such"
check "refuses that the owner may only read" 2 "lone must be one of the users, and not the first" lone READS_ONLY=lone
check "makes it with both" 0 "Made: database lone" lone CONNECTIONS=10 LIMIT_SECONDS=1 EXTENSIONS="citext pg_trgm" READS_ONLY=lone_reader
check "the extensions are there" 0 "^citext pg_trgm$" as lone/URL -c "select string_agg(extname, ' ' order by extname) from pg_extension where extname <> 'plpgsql'"
check "a query that takes too long is stopped" 1 "statement timeout" as lone/URL -c "select pg_sleep(3)"
check "and so is an open transaction that does nothing" 0 "^1s 1s$" as lone/URL -c "select current_setting('statement_timeout'), current_setting('idle_in_transaction_session_timeout')"
check "a program may ask for more, for example while it loads" 0 "^loaded$" as lone/URL -c "set statement_timeout = 0" -c "select 'loaded' from pg_sleep(2)"
check "only its own users may connect, not even the main one" 0 "^lone lone_reader$" r psql -qAt -d "$A/postgres" -c "select string_agg(distinct case grantee when 0 then 'everybody' else pg_get_userbyid(grantee)::text end, ' ') from pg_database, aclexplode(datacl) where datname = 'lone'"
as lone/URL -c "create table made_later (x int); insert into made_later values (7); create schema other; create table other.also (x int); insert into other.also values (8)" >/dev/null
check "the reader sees tables made later, in every schema" 0 "^7 8$" as lone/READER_URL -c "select m.x, a.x from made_later m, other.also a"
check "it changes nothing" 1 "read-only transaction" as lone/READER_URL -c "insert into made_later values (1)"
check "not even when it asks for writing" 1 "permission denied for table made_later" as lone/READER_URL -c "set default_transaction_read_only = off" -c "delete from made_later"
check "and makes no table" 1 "permission denied for schema public" as lone/READER_URL -c "set default_transaction_read_only = off" -c "create table mine (x int)"
check "its user gets into no other database" 2 "permission denied for database" r bash -c 'psql -d "$(sed "s#/lone\$#/one#" "$1/lone/URL")" -c "select 1"' _ "$W"
check "and nobody else into it" 2 "permission denied for database" r bash -c 'psql -d "$(sed "s#/two\$#/lone#" "$1/many/hub/URL")" -c "select 1"' _ "$W"

echo "- copying"
r psql -q -d "$O/app" -c 'select pg_sleep(60)' >/dev/null 2>&1 & sleeper=$!; sleep 1
check "refuses while a program is still connected" 2 "other connections" copy app two take
r psql -q -d "$O/postgres" -c "create role normal login password 'test-only'"
asked() { r bash -c 'echo "$1" > "$2/normal.old"; echo "app $2/normal.old -" > "$2/normal"; exec move/all.sh connected "$2/normal"' _ "postgres://normal:test-only@$OH/app" "$W"; }
check "a normal user sees it too, though Postgres tells them nothing about it" 2 "^app: 1 programs are still connected" asked
r psql -q -d "$O/postgres" -c "select pg_terminate_backend(pid) from pg_stat_activity where datname='app'" >/dev/null; wait "$sleeper" 2>/dev/null || true
check "and nobody when it has gone" 0 "^Nobody is connected to any of these 1 databases" asked
check "puts it into the new one as a normal owner, with hidden rows, and proves it" 0 "^PROVEN THE SAME: 11 tables, 20[0-9]* rows" copy app one put
check "says which rights it left out" 0 "Left out: rights of app_api app_worker" cat "$out/$n.txt"
check "notices that rights are missing" 1 "MISSING RIGHTS" copy app one rights
check "nobody wrote since" 0 "Nobody wrote" copy app one still
check "refuses to copy over existing data" 2 "not empty" copy app one put
check "an owner who may not see all rows gets an error, not a wrong yes" 2 "row-level security" r bash -c "OLD_URL='$O/app' NEW_URL=\"\$(cat $W/app/OWNER_URL)\" move/compare-postgres.sh $W/c0"
check "the new owner has everything, and the row rules bind even them" 0 "^0 t t" as app/OWNER_URL -c "select (select count(*) from secrets_by_owner), relrowsecurity, relforcerowsecurity from pg_class where relname = 'secrets_by_owner'"

fi; if is damage; then echo "- noticing damage"; fresh; copy app one put > "$out/put.txt"
compare() { r env OLD_URL="$O/app" NEW_URL="$A/app" move/compare-postgres.sh "$W/c$RANDOM$RANDOM"; }
check "old and new are the same" 0 "SAME:" compare
damage() { new "$2"; check "notices: $1" 1 "$3" compare; new "$4"; }
damage "one changed letter" "update people set note = note || 'x' where id = 77" "public.people" "update people set note = left(note, -1) where id = 77"
damage "one changed byte in a large file" "update files set body = set_byte(body, 3000000, 1 - get_byte(body, 3000000) % 2) where id = 1" "public.files" "update files set body = (select decode(repeat(md5('1'), 250000), 'hex')) where id = 1"
damage "values swapped between two rows" "update orders set cents = case id when 5 then 18 else 15 end where id in (5,6)" "public.orders" "update orders set cents = id * 3 where id in (5,6)"
damage "a missing double" "delete from no_key where ctid = (select min(ctid) from no_key where a = 'same')" "public.no_key: 5, 4" "insert into no_key values ('same', 1)"
damage "empty text instead of nothing" "update people set name = '' where id = 7" "public.people" "update people set name = null where id = 7"
damage "a time off by a millionth of a second" "update people set joined = joined + interval '1 microsecond' where id = 9" "public.people" "update people set joined = joined - interval '1 microsecond' where id = 9"
damage "a hidden row of a protected table" "update secrets_by_owner set body = 'z' where id = 2" "secrets_by_owner" "update secrets_by_owner set body = 'y' where id = 2"
damage "a counter that is behind" "select setval('people_id_seq', 5)" "COUNTERS BEHIND" "select setval('people_id_seq', 20000)"
damage "a missing index" "drop index people_joined" "DIFFERENT STRUCTURE" "create index people_joined on people (joined)"
damage "a missing row rule" "drop policy own on secrets_by_owner" "DIFFERENT STRUCTURE" "create policy own on secrets_by_owner to app_api using (owner = current_setting('app.owner', true))"
damage "row rules that no longer bind the owner" "alter table secrets_by_owner no force row level security" "DIFFERENT STRUCTURE" "alter table secrets_by_owner force row level security"
damage "a switched off trigger" "alter table orders disable trigger t" "DIFFERENT STRUCTURE" "alter table orders enable trigger t"
damage "a changed function" "create or replace function touch() returns trigger language plpgsql as \$\$ begin return null; end \$\$" "DIFFERENT STRUCTURE" "create or replace function touch() returns trigger language plpgsql as \$\$ begin return new; end \$\$"
damage "AND turned into OR in a rule" "alter table orders drop constraint sane, add constraint sane check (cents between 0 and 1000000000 or person > 0 and coalesce('x) AND (y', '') <> '')" "DIFFERENT STRUCTURE" "alter table orders drop constraint sane, add constraint sane check (cents between 0 and 1000000000 and person > 0 and coalesce('x) AND (y', '') <> '')"
damage "brackets that change what a rule means" "alter table orders drop constraint grouped, add constraint grouped check (cents > -1 and (person > 0 or id > 0))" "DIFFERENT STRUCTURE" "alter table orders drop constraint grouped, add constraint grouped check ((cents > -1 and person > 0) or id > 0)"
check "after repairing everything they are the same again" 0 "SAME:" compare

fi; if is users; then echo "- users and their rights"; fresh
check "keeps the rights of all users" 0 "All [0-9]* old rights are there" copy app one RIGHTS=keep put
check "says whose rights for later tables it moved" 0 "of postgres now count for tables that app_migrator makes" cat "$out/$n.txt"
as app/OWNER_URL -c "create table made_later (x int)" >/dev/null
check "a table made later gets its rights by itself" 0 "^0$" as app/API_URL -c "select count(*) from made_later"
check "but not more than before" 1 "permission denied" as app/API_URL -c "insert into made_later values (1)"
as app/OWNER_URL -c "drop table made_later" >/dev/null
check "a protected row is visible to the right user only" 0 "^x$" as app/API_URL -c "set app.owner = 'a'" -c "select body from secrets_by_owner"
new "revoke select on secrets_by_owner from app_api"
check "notices one missing right" 1 "secrets_by_owner.*app_api.*SELECT" copy app one rights
drop app; make app $W/one/old.language other >/dev/null
check "says which users are missing, before it changes anything" 2 "must exist in the new database first: app_api" copy app one put
drop app other; make app $W/one/old.language >/dev/null

echo "- things that go wrong"
r bash -c 'cd "$1"; cp -r one broken; f=$(ls -S broken/dump/*.dat* | head -1); head -c 1000 "$f" > x; cat x > "$f"' _ "$W"
check "a damaged copy is not used, and the damaged file is named" 2 "broken is damaged.*dump/" copy app broken put
r bash -c 'cd "$1/broken"; find . -type f ! -name complete | xargs sha256sum > ../sealed; mv ../sealed complete' _ "$W"
check "a copy that was damaged before it was sealed fails too" 1 "" copy app broken put
check "and leaves the new database empty" 0 "^0$" r psql -qAt -d "$A/app" -c "select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where relkind='r' and nspname !~ '^(pg_|information_schema)'"
r bash -c 'cd "$1"; cp -r one half; rm half/old.content; cp -r one unsealed; rm unsealed/complete' _ "$W"
check "an unfinished copy is not used" 2 "holds no finished copy" copy app half put
check "nor one whose last step is missing" 2 "holds no finished copy" copy app unsealed put
check "the old database did not change" 0 "yes" bash -c "[ '$before' = '$(print)' ] && echo yes"

echo "- a rehearsal in the same databases as the real day"; drop app
again() { r env ADMIN_URL="postgres://rds_main:test-only@$NH/postgres" "$@"; }
check "makes a database for a rehearsal" 0 "Made: database app" r env PRACTICE=yes ADMIN_URL="postgres://rds_main:test-only@$NH/postgres" HOST="$NH" SECRETS="$W/app" STORE="bash $W/store" URL_TAIL='' \
  move/new-database.sh app $W/one/old.language app_migrator=OWNER_URL app_api=API_URL app_worker=WORKER_URL
check "no real copy gets in" 2 "still marked for practice" copy app one put
copy app try PRACTICE=yes take > "$out/try.txt"
check "a practice copy does" 0 "^PROVEN THE SAME" copy app try PRACTICE=yes put
as app/API_URL -c 'select pg_sleep(20)' >/dev/null 2>&1 & sleeper=$!; sleep 1
check "is not emptied while a program is connected" 1 "being accessed by other users" again move/empty-databases.sh
r psql -q -d "$A/postgres" -c "select pg_terminate_backend(pid) from pg_stat_activity where datname='app'" >/dev/null; wait "$sleeper" 2>/dev/null || true
check "is emptied when nobody is" 0 "^app is empty again" again move/empty-databases.sh
check "then the real copy gets in, with the same users, addresses and sorting" 0 "^PROVEN THE SAME" copy app one put
check "and nobody else may connect than before" 0 "^app_api app_migrator app_worker C.UTF-8$" r psql -qAt -F ' ' -d "$A/postgres" -c "select string_agg(distinct pg_get_userbyid(grantee)::text, ' ' order by pg_get_userbyid(grantee)::text), datcollate from pg_database, aclexplode(datacl) where datname = 'app' group by datcollate"
check "real data is never emptied" 2 "app has no practice mark, so it may hold real data" again move/empty-databases.sh app
check "not without a name either" 0 "^Done: 0 databases" again move/empty-databases.sh
drop app; make app $W/one/old.language >/dev/null; copy app try PRACTICE=yes put > "$out/try2.txt"
check "a practice copy marks its database itself, and it can stay marked for one more" 0 "^Done: 1 databases" again PRACTICE=yes move/empty-databases.sh app
check "so no real copy gets in" 2 "still marked for practice" copy app one put
drop app

fi; if is live; then echo "- a practice copy while people work, then the real one"; fresh
r bash -c "i=0; while :; do i=\$((i+1)); echo \"insert into people (name) values ('new \$i'); update orders set cents = cents + 1 where id = \$i % 500; delete from people where id = \$i + 600;\" || exit; done | psql -q -d '$O/app'" >/dev/null 2>&1 & writer=$!; sleep 1
check "copies a database that is in use, and proves it" 0 "^PROVEN THE SAME" copy app practice PRACTICE=yes all
check "people were really writing meanwhile" 1 "SOMEBODY WROTE" copy app practice still
r psql -q -d "$O/postgres" -c "select pg_terminate_backend(pid) from pg_stat_activity where datname='app'" >/dev/null; wait "$writer" 2>/dev/null || true
drop app; make app_real $W/practice/old.language real >/dev/null # now the user that the row rules name is missing
r psql -q -d "$O/postgres" -c 'create database small' >/dev/null; r psql -q -d "$O/small" -c "create table t as select 1 a" >/dev/null; make small_real - small >/dev/null
r bash -c "echo '$O/app' > $W/a.old; echo '$O/small' > $W/s.old; printf 'app $W/a.old $W/app_real/OWNER_URL\nsmall $W/s.old $W/small_real/OWNER_URL OTHER_SORTING=yes\n' > $W/list"
r psql -q -d "$O/small" -c 'select pg_sleep(60)' >/dev/null 2>&1 & sleeper=$!; sleep 1
check "all at once: nothing starts while one app still runs" 2 "small: 1 programs are still connected" r env SOME=yes move/all.sh $W/list $W/all0
r psql -q -d "$O/postgres" -c "select pg_terminate_backend(pid) from pg_stat_activity where datname='small'" >/dev/null; wait "$sleeper" 2>/dev/null || true
check "all at once: refuses when a user of the rules is missing" 1 "NOT ALL are proven" r env SOME=yes move/all.sh $W/list $W/all1
drop small_real small; make small_real - small >/dev/null; r psql -q -d "$A/postgres" -c 'create role app_api' >/dev/null
check "all at once: both are copied and proven" 0 "All 2 databases are copied and proven" r env SOME=yes move/all.sh $W/list $W/all2

echo "- in parts, as when no place reaches both sides"
drop small_real small; make small_real - small >/dev/null
r bash -c "echo 'small $W/s.old -' > $W/old-side; echo 'small - $W/small_real/OWNER_URL OTHER_SORTING=yes' > $W/new-side"
put_in() { r env SOME=yes move/all.sh put $W/new-side "$W/$1"; }
check "practice: takes one" 0 "^All 1 databases are taken" r env PRACTICE=yes move/all.sh take $W/old-side $W/try
check "a practice copy is never put in for real" 2 "only a practice copy" put_in try
check "the old side: takes one" 0 "^All 1 databases are taken" r move/all.sh take $W/old-side $W/far
r bash -c 'cd "$1"; cp -r far lost; rm "$(ls lost/small/dump/*.dat* | head -1)"; mkdir empty' _ "$W"
check "the new side: refuses when a file got lost on the way" 2 "small.*is damaged" put_in lost
check "refuses when a database never arrived" 2 "^STOPPED: not every copy is complete. Nothing was written" put_in empty
check "refuses when databases are missing from the list" 2 "not in the list: accounts briefcase calc" r move/all.sh put $W/new-side $W/far
check "the first wave asks only for the core" 2 "not in the list: accounts contacts interfaces organizations payments. Nothing" r env ONLY=core move/all.sh put $W/new-side $W/far
check "the second wave asks for all others" 2 "not in the list: briefcase calc commit dm extend hook present remind starter waveform write. Nothing" r env ONLY=others move/all.sh put $W/new-side $W/far
check "puts it in and proves it" 0 "^All 1 databases are copied and proven" put_in far
check "the old side: nobody wrote since" 0 "^Nobody wrote to any of these 1 databases" r move/all.sh still $W/old-side $W/far
r bash -c "echo '$O/no_such_database' > $W/gone; echo 'small $W/gone -' > $W/gone-side; mkdir -p $W/bare/small; : > $W/bare/small/old.writes"
check "the old side: no answer is not a yes" 1 "doesn't answer, so nobody knows" r move/all.sh still $W/gone-side $W/far
check "nor is a copy without a number" 1 "doesn't say how much was written" r move/all.sh still $W/old-side $W/bare
r psql -q -d "$O/small" -c 'insert into t values (2)' >/dev/null
check "the old side: notices that somebody wrote" 1 "^SOMEBODY WROTE" r move/all.sh still $W/old-side $W/far
fi; [ "$failed" = 0 ] && echo "All $n checks passed (${part:-all parts}, Postgres $old_v to $new_v)."; exit "$failed"
