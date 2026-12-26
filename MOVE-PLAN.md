# Moving without losing data

Last updated: 2026-12-26. A plan only: nothing here has been started. It starts on the CTO's word.

## The three promises

1. **The old side is only read.** We copy, and never move or delete. Old servers and databases stay for at least 30 days, switched off but complete.
2. **Nobody writes in two places.** The old program stops before the last copy starts, and it can't be started again by accident.
3. **No switch without proof.** `move/compare-postgres.sh` checks every table: number of rows, content, structure, counters. One difference stops the move.

## Before the first project

1. Staging runs, with made-up data only. Real data never goes to staging.
2. Production runs with the sample app, and the tests of the special cases have passed (`SPECIAL-CASES.md`).
3. **A restore was really tried:** take a backup of the new database server, restore it, and compare it.
4. Every old database and folder has a fresh backup, kept apart from its server.
5. The waiting time of all addresses in DNS (TTL) is 60 seconds, set a day before, so a switch works within minutes.

## The steps for each project

**Rehearsal, days before.** Nobody notices it.
1. Copy last night's backup into an empty rehearsal database on the new production server, not staging. Run `migrate`, the new program and its `move-data`.
2. Compare. Measure how long everything takes. That is the length of the real break.
3. Check that saved secrets still open: read one encrypted record. **Encryption and signing keys move unchanged.** A new key would lock people out or make data
   unreadable, and a comparison doesn't notice that.

**The move.** Everyone who uses the app waits as long as the rehearsal took.
1. Stop the old program and every worker and timer that writes. Lock the old database against writing.
2. Take one last backup of the old side.
3. Copy and compare: `move/copy-postgres.sh` for Postgres, which compares by itself; the project's `move-data` for SQLite and files. Files already in S3
   stay in their bucket; the new program gets access to it.
4. Only then `migrate`, because a new version may change the structure on purpose.
5. Start the new copies. We test them alone first, through the new load balancer's own address: sign in, read old data, save something new, open an old file.
6. Switch `backend.<app>` in DNS (Namecheap) to the new load balancer.
7. Watch for one hour: errors, speed, sign-ins. Compare the numbers of new records with a normal day.

**The way back**

| When | What we do | What is lost |
|---|---|---|
| Before step 6 | Unlock the old database, start the old program | Nothing |
| After step 6 | Close the app. Copy the new database back into a **new, empty** one next to the old one, compare, start the old program with it, switch DNS back | Nothing, but it takes as long as the move |
| After a new version has changed the structure | The old program may refuse the new structure. Then we repair forward | Nothing |

Never copy back over the old database. It is the last proof of what was there.
Each project's manager says before the move whether its old program can read the new structure. Contacts already said no: there, step 6 is the point of no return.

## The order

Every app is moved alone. Apps reach each other through public addresses, so old and new ones work side by side.

| Step | Projects | Why here |
|---|---|---|
| 0 | Sample app | Tries out everything without real data |
| 1 | **Accounts** | Every app signs in through it. Its address is needed first |
| 2 | Hook | Nearly unused today, so it is the safest test of the whole way with a real app |
| 3 | Organizations, Contacts, Interfaces, Ting | Many others ask them |
| 4 | Commit, Remind, DM, Extend, Waveform | Postgres already |
| 5 | Payments | Real money. Only when the way has worked several times. Razorpay's messages must be repeated or checked after the break |
| 6 | Calc, Write, Present, Briefcase | Many files, converters |
| 7 | Apps, Starter, Browser, Connect | From SQLite to Postgres |
| 8 | Space Station, Stream, Ring | Special cases |

## Where the data is today

From the projects' own pages. `data_today` in each `deploy/pod.yaml` decides, and must be checked on the old server before the rehearsal.

| Today | Projects | How it moves |
|---|---|---|
| Postgres on the app's own or a shared app server | Accounts, Interfaces, Payments, Contacts, Organizations, Hook, Calc, Present, Write, Space Station (says so), Waveform (to check) | Copy and compare |
| Postgres run by AWS (RDS) | Extend (says so), Commit, Remind, DM, Briefcase (to check) | Copy and compare |
| SQLite | Apps, Browser, Connect, Ring, Starter, Ting | The project's own `move-data` |
| One file with room settings | Stream | `move-data` |
| Files in a folder | Interfaces, Calc, Present, Write, and others that say so in `files` | `move-data` to S3, with checksums |
| ClickHouse | Space Station | Backup, restore on a new server, compare counts and checksums per month |

## Special care

- **Database users.** Hook, Commit and Briefcase use several, and Hook's, DM's and Briefcase's rows are protected by rules per user. Create the users first, or the copy stops
  (it stops, it does not skip). RDS lets nobody see all rows of a protected table. So the script compares the rows before it switches the rules on.
- **Regions.** Servers are in four US regions today. Copies between regions go encrypted, through a private bucket, never over open database ports.
- **Webhooks and timers.** While an app is closed, others keep sending to it. Senders repeat for a while; each manager says for how long, and that is the
  longest break allowed.
- **Everyone signs in again** in some apps because of the new addresses. That comes from the address change, not from this move.

## Tested
`tests/move/run.sh` copies made-up data between two Postgres versions as a user without administrator rights, then damages the copy in nine ways. The results are in
`tests/move/RESULTS.md`. Not tested: RDS itself, large databases, and the projects' `move-data` commands (each project tests its own).
