# Copying a Postgres database without losing anything

Last updated: 2026-12-26. For the person or program that does the copy. Tested by `tests/move/run.sh`; not yet tried on RDS itself.

It needs `bash`, and `psql`, `pg_dump` and `pg_restore` that are not older than either database. The image `postgres:18` has all of it. It needs only
two addresses, so it can run anywhere that reaches both. **For our move no place does, so the two halves run apart:** each old database is read right
where it is, the copy goes through our backup storage, and a pod in the cluster puts it into the new database. People's data stays inside AWS.

| Script | What it does |
|---|---|
| `copy-postgres.sh` | Copies one database and proves it. Both halves at once, or `take` (old side) and `put` (new side) apart |
| `new-database.sh` | Makes the empty database and its users, and stores their addresses in Parameter Store without showing them |
| `new-databases.sh` | The same for all apps, from the list `databases.txt`: which users, who owns the database, how many connections. It stops at the first mistake |
| `empty-databases.sh` | After a rehearsal: the new databases become empty again, with the same users and addresses. It touches only databases that are marked for practice |
| `all.sh` | The real thing: checks that every app has stopped, then copies all databases from the same pause. In one go, or in parts: `connected`, `take`, `put`, `still` |
| `pod.sh` | Makes the pod in the cluster for the second half. It fetches the copies over short-lived links and runs `all.sh put` |
| `send-files.sh` | Gives an old server's files to the app's own `move-data` in the cluster, and waits for its result. With `LINK=yes` the pod fetches them itself |
| `fetch.py`, `relay.py` | Run inside the pods: fetching over a link, and the door to the new database |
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

**A whole rehearsal in the real new databases,** while every app is still paused: make them with `PRACTICE=yes move/new-databases.sh`, and `take` and `put` with `PRACTICE=yes`. That marks each
database, and no real copy gets in while the mark is there. Afterwards `move/empty-databases.sh` empties exactly the marked ones.
Then `deploys/by_hand.py again APP` runs `migrate` once more, if the app's commit is still the same on the day.

## The real copy
Every app has stopped, timers and backup timers too. Each list has one line per database: name, old address, new address ("-" where this side has none), settings.

1. **Old side, everywhere:** `move/all.sh connected LIST`. Go on only when nobody is connected to any database, on every server.
2. **Old side:** `move/all.sh take LIST FOLDER`. A finished copy ends with a seal, a sum of each of its files. FOLDER/NAME goes as a plain tar into the backup storage.
3. **New side:** `move/pod.sh start DATABASE_HOST`, then for each database `move/pod.sh fetch copies/NAME`, and `move/pod.sh save` for the list and the new addresses.
4. `move/pod.sh run /move/all.sh put /work/list /work/copies`. In two waves: with `ONLY=core`, later with `ONLY=others` (a list for each). It then asks only for the databases of that wave. A long silent `kubectl exec` can break off, so start it in the background inside the pod and read its result from a file. It writes nothing as long as one copy is missing, unfinished, damaged or only from a practice,
   or as long as a database of `databases.txt` isn't in the list. Then it puts in and compares all of them.
5. **Old side:** `move/all.sh still LIST FOLDER`: did anybody write since then? Ask once more just before the addresses change.
   A restored copy (Briefcase) counts its writes from 0, so `still` must ask the live database, with the live number from before the snapshot in `old.writes`.
6. Only when all of them are copied and proven: run each app's `migrate`, then its rights file if it has one.
   If rights were left out: `copy-postgres.sh rights FOLDER` shows whether every user has its old rights again.
7. At the end: `move/pod.sh away`. It deletes the pod and the copies in it.

From a place that reaches both sides, `move/all.sh LIST FOLDER` does steps 1, 2, 4 and 5 in one go.

## Old files and SQLite: the app's own `move-data`
It runs in the cluster, with the app's own image, secrets and rights, while the app is paused. `apps/<app>/production/settings.yaml` says how:
```yaml
paused: true
move_data:
  commands: [[/server, move-data, --from, /old]]
```
1. `deploys/by_hand.py release APP` records the release. The cluster runs `migrate`; then a pod waits for the files. (Connect: `before_migrate: true`, the other way round.)
2. `COPYFILE_DISABLE=1 tar -C FOLDER -cf - . | move/send-files.sh APP`. The files go straight into that pod, are checked with a SHA-256, and are gone with the pod.
   **Large files don't go through your computer:** `LINK=yes move/send-files.sh APP < TWO_LINES`. The two lines are a short-lived link to the tar and its SHA-256, and the pod fetches it itself.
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
| Remind | 17, RDS | Then `runtime-grants.sql`. Its second database, `remind_test`, has no old one and starts empty |
| DM | 17, RDS | Two schemas, audio in rows. Two users: `dm` and `dm_accounts_runtime`. Its `migrate` gives the rights again. Proven with its own test data from 17 to 18: 74 tables, 6,637 rows |
| Briefcase | 17, RDS | 38 tables with forced row rules, `RIGHTS=keep`. Three users with exactly their old names, the owner first, made before the copy. They stand in a private list (`LIST=FILE`); only the worker may skip row rules (`SKIPS_ROW_RULES`), the API may not. After its files are in the new bucket: `tar -cf - -T /dev/null \| move/send-files.sh briefcase`. That sends nothing, but starts its own check, which reads every file and compares it with the database |

Every app's encryption keys move unchanged. A comparison can't notice a wrong key: read one encrypted record afterwards.
