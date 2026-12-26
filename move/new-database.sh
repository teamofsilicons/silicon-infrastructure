#!/usr/bin/env bash
# Makes one empty database and its users on the new server, sorted like the old one, and stores the sign-ins. It never touches one that exists.
#
#   ADMIN_URL=... HOST=... SECRETS=/silicon/production/hook move/new-database.sh hook LANGUAGE_FILE hook_migrator=HOOK_MIGRATOR_URL hook_api=DATABASE_URL ...
#
# The first user owns the database: the migrator, if the app has one, because only the owner may make tables in it.
# After each "=" stands the name under which its address is stored: SECRETS/NAME. NAME,NAME stores the same one twice. Nothing secret is printed.
# LANGUAGE_FILE is `old.language` from copy-postgres.sh take, or "-" for the server's own.
#   PRACTICE=yes                         for a rehearsal: marks it, so that empty-databases.sh may empty it, and no real copy gets in before
#   SKIPS_ROW_RULES="app_worker"         users that may see all rows (BYPASSRLS)
#   CONNECTIONS=40                       most connections for each user
#   LIMIT_SECONDS=60                     most time for one query, and for an open transaction that does nothing. A program can still ask for more by itself
#   EXTENSIONS="vector"                  extensions that only the main user may add. They come from the server's own list
#   READS_ONLY="app_reader"              users that may only read, but every table that the owner makes later
#   URL_TAIL='?sslmode=verify-full&sslrootcert=/certificates/rds.pem'
#   STORE='command'                      gets the name as last argument and the value on its input. Without it: AWS Parameter Store, encrypted
set -euo pipefail; umask 077; . "$(cd "$(dirname "$0")" && pwd)/facts.sh"
: "${ADMIN_URL:?}" "${HOST:?}" "${SECRETS:?}"; db="${1:?name of the database}"; like="${2:?language file or -}"; shift 2; [ $# -gt 0 ] || { sed -n 2,17p "$0"; exit 2; }
ok='^[a-z][a-z0-9_]{0,62}$'; tail="${URL_TAIL-?sslmode=verify-full&sslrootcert=/certificates/rds.pem}"
admin() { psql -X -v ON_ERROR_STOP=1 -qAt -d "$ADMIN_URL" "$@"; }
store() { if [ -n "${STORE:-}" ]; then $STORE "$1"; else aws ssm put-parameter --type SecureString --name "$1" --value file:///dev/stdin >/dev/null; fi; }
[[ "$db" =~ $ok ]] || { echo "STOPPED: a wrong database name"; exit 2; }
[[ "${LIMIT_SECONDS:-1}" =~ ^[1-9][0-9]*$ ]] || { echo "STOPPED: LIMIT_SECONDS is not a number of seconds"; exit 2; }
for u in ${READS_ONLY:-}; do [[ " ${*:2} " == *" $u="* ]] || { echo "STOPPED: $u must be one of the users, and not the first, who owns everything"; exit 2; }; done
for e in ${EXTENSIONS:-}; do [[ "$e" =~ $ok ]] && [ -n "$(admin -c "select 1 from pg_available_extensions where name = '$e'")" ] || { echo "STOPPED: this server has no extension \"$e\". Nothing was changed."; exit 2; }; done
for u in "$@"; do [[ "${u%%=*}" =~ $ok && "$u" == *=?* ]] || { echo "STOPPED: \"$u\" is not user=NAME"; exit 2; }
  [ -z "$(admin -c "select 1 from pg_roles where rolname = '${u%%=*}'")" ] || { echo "STOPPED: the user ${u%%=*} exists already. Nothing was changed."; exit 2; }; done
[ -z "$(admin -c "select 1 from pg_database where datname = '$db'")" ] || { echo "STOPPED: the database $db exists already. Nothing was changed."; exit 2; }
words=""; if [ "$like" != - ]; then read -r c t < <(sed -n '2s/sorting.//p' "$like"); [ -n "$t" ] || { echo "STOPPED: $like is not a language file"; exit 2; }; words="encoding 'UTF8' lc_collate '$c' lc_ctype '$t'"; fi
owner="${1%%=*}"
for u in "$@"; do
  user="${u%%=*}"; password=$(head -c 512 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-40); [ "${#password}" = 40 ] || exit 1
  skips=nobypassrls; [[ " ${SKIPS_ROW_RULES:-} " == *" $user "* ]] && skips=bypassrls
  # The address is stored first. If that fails, there is no user nobody can sign in as.
  for name in $(tr , ' ' <<< "${u#*=}"); do printf 'postgres://%s:%s@%s/%s%s' "$user" "$password" "$HOST" "$db" "$tail" | store "$SECRETS/$name"; done
  admin <<< "create role $user login nosuperuser nocreatedb nocreaterole $skips connection limit ${CONNECTIONS:-40} password '$password'; grant $user to current_user with set true, inherit false;"
  [ -z "${LIMIT_SECONDS:-}" ] || admin -c "alter role $user set statement_timeout = '${LIMIT_SECONDS}s'" -c "alter role $user set idle_in_transaction_session_timeout = '${LIMIT_SECONDS}s'"
done
admin -c "create database $db owner $owner template template0 $words"
admin -c "set role $owner" -c "revoke all on database $db from public"
if [ -n "${EXTENSIONS:-}${READS_ONLY:-}" ]; then # the main user gets into the new database only for this
  me=$(admin -c 'select quote_ident(current_user)')
  { echo "set role $owner; grant connect, create on database $db to $me;"; printf '\\connect %s\n' "$db"
    for e in ${EXTENSIONS:-}; do echo "create extension $e;"; done
    echo "set role $owner;"
    for u in ${READS_ONLY:-}; do echo "grant usage on schema public to $u; alter default privileges grant usage on schemas to $u; alter default privileges grant select on tables to $u;"; done
    echo "revoke connect, create on database $db from $me;"; } | admin
  for u in ${READS_ONLY:-}; do admin -c "alter role $u set default_transaction_read_only = on"; done
fi
[ "${PRACTICE:-}" != yes ] || admin -c "set role $owner" -c "comment on database $db is '$PRACTICE_MARK'"
for u in "$@"; do admin -c "set role $owner" -c "grant connect on database $db to ${u%%=*}"; done
echo "Made: database $db, users ${*%%=*}. Their addresses are stored under $SECRETS/."
