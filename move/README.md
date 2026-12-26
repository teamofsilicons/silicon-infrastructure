# Copying a Postgres database without losing anything

Last updated: 2026-12-26. For the person or program that does the copy. Tested by `tests/move/run.sh`; not yet tried on RDS itself.

It needs `bash`, and `psql`, `pg_dump` and `pg_restore` that are not older than either database. The image `postgres:18` has all of it. It needs only
two addresses, so it can run anywhere that reaches both. Best: a small pod or server in the new network, with a tunnel to the old server
(Session Manager port forwarding). Then nothing is stored on the old server, and people's data stays inside AWS.

| Script | What it does |
|---|---|
| `copy-postgres.sh` | Copies one database and proves it. Both halves at once, or `take` (old side) and `put` (new side) apart |
| `new-database.sh` | Makes the empty database and its users, and stores their addresses in Parameter Store without showing them |
| `new-databases.sh` | The same for all apps, from the list `databases.txt`: which users, who owns the database, how many connections. It stops at the first mistake |
| `all.sh` | The real thing: checks that every app has stopped, then copies all databases from the same pause |
| `send-files.sh` | Gives an old server's files to the app's own `move-data` in the cluster, and waits for its result |
| `compare-postgres.sh` | Compares two databases once more |

## What is proven
Tables, number of rows, content of every row, counters, extensions, keys, indexes, triggers, functions, views, types, row rules, encoding and sorting. With
`RIGHTS=keep` also who may do what. One difference, and it ends with an error.

It never writes to the old database. It refuses a new database that already holds something, so nothing can be overwritten, and it never deletes.
To try again, make another empty database.

## Practice: the app keeps running
```sh
OLD_URL=... PRACTICE=yes move/copy-postgres.sh take /work/hook
ADMIN_URL=... HOST=... SECRETS=/silicon/practice/hook move/new-database.sh hook_practice /work/hook/old.language hook_practice=DATABASE_URL
NEW_URL=... PRACTICE=yes move/copy-postgres.sh put /work/hook
```
The copy shows one frozen moment, so it can be compared although people keep working. The last line says how long it took: that is the length of the pause.
**A practice copy holds real messages that wait to be sent.** Its pods must have practice mode on (`practice: true`), or real people get them.

## The real copy
1. Every app has stopped, timers and backup timers too.
2. `move/all.sh LIST FOLDER`. It starts only when nobody is connected to any of the old databases.
3. Only when it says "All ... databases are copied and proven": run each app's `migrate`, then its rights file if it has one.
4. If rights were left out: `move/copy-postgres.sh rights FOLDER` shows whether every user has its old rights again.
5. Just before the addresses change: `move/copy-postgres.sh still FOLDER` for each. It notices an old program that came back by itself.

## Old files and SQLite: the app's own `move-data`
It runs in the cluster, with the app's own image, secrets and rights, while the app is paused. `apps/<app>/production/settings.yaml` says how:
```yaml
paused: true
move_data:
  commands: [[/server, move-data, --from, /old]]
```
1. `deploys/by_hand.py release APP` records the release. The cluster runs `migrate`; then a pod waits for the files. (Connect: `before_migrate: true`, the other way round.)
2. `COPYFILE_DISABLE=1 tar -C FOLDER -cf - . | move/send-files.sh APP`. The files go straight into that pod, are checked with a SHA-256, and are gone with the pod.
3. "ITS DATA IS IN PLACE": `deploys/by_hand.py start APP`. "FAILED": read what it says, put it right, `deploys/by_hand.py again APP`, and send the files again.

Until step 3 no server, worker or timed job of the app runs.

## Users
- **The old user must see all rows.** On an app's own server that is `postgres`. On RDS it is the main user, if no table has row rules; else a user that may skip
  them. If there is none, restore a snapshot into a throwaway RDS server and make one there. The live server stays as it is.
- **One rule for the owner:** the user that runs `migrate` owns the database, because only the owner may make tables. That is `<app>_migrator`, if the app has one
  (Hook, Remind), otherwise a user called like the app. `databases.txt` has them all.
- **The names must be the same as today only for Briefcase,** because its row rules and rights name them, the owner too. `old.rule-users` from `take` lists them.
- **Rights are left out by default**, because the old ones name users that may not exist. Hook, Commit, DM and Remind give them again with their own `migrate` or grants file.
  Briefcase needs `RIGHTS=keep`: its rights were given by old migrations that don't run again. Rights for tables that are made later then belong to the new owner, and the tool says so.
- Put passwords into a file (`PGPASSFILE`) and leave them out of the addresses if others can see the running programs on that computer.

## Per project
From the project managers and the AWS manager's list of 26 December. `take` reads the real version again. Everything together is only about 1.3 GB.

| Project | Version | Special |
|---|---|---|
| Accounts | 16 | Photos are in the database. Same pause as Organizations. **Always run its `migrate` before the first start:** it saves transaction numbers of the old server (`xid8`), and `migrate` puts that right |
| Organizations | 16 | Logos up to 2 MB. Same pause as Accounts |
| Contacts | 16 | Its messages for Ting wait in `outbox`: same pause as Ting |
| Present | 16 | Nothing special |
| Interfaces, Payments | 16 | Payments: at most a few hours of pause, then look whether Razorpay switched its webhook off |
| Write | 16 | Recordings up to 64 MB in one row. Its sorting must be the same |
| Calc | 16 | Extension `citext`. Its backup timer starts the app again: stop the timer first |
| Commit | 18, RDS | Two schemas. Rights come from its `migrate` |
| Hook | 16 | 16 tables with row rules: take it as `postgres`. Stop before Ting, start after Ting |
| Extend, Starter | 18, RDS | Starter also has files and one SQLite file, which its own `move-data` takes |
| Waveform | 18, RDS | Audio up to 25 MB per row. Let running requests finish first (10 minutes) |
| Remind | 17, RDS | Then `runtime-grants.sql`. A second database for tests, with one schema for each test environment and two owners |
| DM | 17, RDS | Two schemas, audio in rows. Two users: `dm` and `dm_accounts_runtime`. Its `migrate` gives the rights again. Proven with its own test data from 17 to 18: 74 tables, 6,637 rows |
| Briefcase | 17, RDS | 38 tables with forced row rules, `RIGHTS=keep`. Three users with exactly their old names, the owner first, made before the copy. They stand in a private list (`LIST=FILE`); only the worker may skip row rules (`SKIPS_ROW_RULES`), the API may not. After its files are in the new bucket: `tar -cf - -T /dev/null \| move/send-files.sh briefcase`. That sends nothing, but starts its own check, which reads every file and compares it with the database |

Every app's encryption keys move unchanged. A comparison can't notice a wrong key: read one encrypted record afterwards.
