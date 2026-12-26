# Moving without losing data

Last updated: 2026-12-26. A plan only: nothing here has been started. The steps for everybody are in [FINAL-DEPLOYMENT.md](FINAL-DEPLOYMENT.md); this page is about the data.

## The three promises

1. **The old side is only read.** We copy, and never move or delete. Old servers and databases stay as the way back.
2. **Nobody writes in two places.** The old programs stop before the last copy starts.
3. **No switch without proof.** `move/copy-postgres.sh` compares every row, counter and rule. One difference stops the move.

## Practice, while the live apps keep running

1. Copy each database into `<app>_practice` on the new server (`move/README.md`). The tool looks at one frozen moment, so the comparison is exact although people work.
2. Start the pods in **practice mode**. A copy contains real messages, reminders, webhooks and payments that wait to be sent, and some programs delete files. So practice pods:
   - get **no real secret**, only the address of their own copied database. Every other key is made up in the right format;
   - reach only each other, the database and their own practice buckets, nothing else;
   - run no workers and no timed jobs. Where the timer is inside the server, the app needs a switch for it first (table below).
3. Before the server starts: `migrate`, then the app's own `move-data`. Then start it, sign in, read old data, save something new, open an old file, open one encrypted record.
4. Write down how long everything took. That is the length of the pause.

### What must be true before a practice copy

| App | Condition |
|---|---|
| Accounts | From commit `3606281` on. `ACCOUNTS_WORKER_ENABLED=false` (in `settings.yaml` under `env_unlisted`) and `ACCOUNTS_ENVIRONMENT=test`, or it sends waiting webhooks, emails and SMS. Also `ACCOUNTS_DELIVERY=local` and `ACCOUNTS_REPORT_RECIPIENTS=nobody@example.com`: left out, bug reports go to the three real people in the program. `migrate` before the first start, because of the transaction numbers (`xid8`) |
| Payments | Met from commit `9550458` on: `PAYMENTS_TIMER=off`, because the timer renews subscriptions and charges cards. Also `PAYMENTS_ENVIRONMENT=staging` and made-up keys. If its log doesn't say "PAYMENTS_TIMER is off", stop it at once. Compare before `migrate`, which adds columns. Nobody can sign in there, so it proves only the start, `migrate` and the comparison |
| Browser | `SB_PRACTICE_COPY=true` is tested |
| Waveform | `WAVEFORM_TIMED_WORK` exists. The made-up `WAVEFORM_ENCRYPTION_KEY` has 64 characters from 0-9 and a-f |
| Contacts | A made-up `CONTACTS_ENCRYPTION_KEY`, so that nobody's real sign-in is used up |
| Calc, Extend, Ring | A bucket of their own: they delete files that the copied database doesn't name |
| Briefcase | A third bucket, and no right to take on roles in other people's accounts |
| Connect | No server on a copy of real records at all. `move-data` compares every record; its pods practise with made-up data |

Webhooks between our apps can't be tested in the practice, because apps refuse private addresses. So one real webhook from Accounts to another app is tested right after the move.

## The pause: all apps at once, back in two waves

All last copies come from the same pause, because apps remember how far they have read each other. Organizations, for example, keeps its place in Accounts' list of events.
**The core comes back first, but it stops last,** Accounts at the very end. So no copied app remembers a place in Accounts' list that the copied Accounts doesn't have yet.

1. **Stop** all old programs, workers, timers and backup timers. Let long requests finish first (Waveform: 10 minutes). Calc's backup timer would start Calc again, so it stops first.
2. **Copy and compare** all Postgres databases with `move/all.sh`. It starts only when nobody is connected any more. 
3. Each app's `migrate`, with `paused: true`: nothing else of the app starts. Check the rights with the tool.
   Then `move-data` for the apps with SQLite or files. **Always in this order** (only Connect's `move-data` comes before its `migrate`, `before_migrate: true`), and the server starts only when `move-data` has ended with 0: a running server writes at once, and then the comparison fails.
4. **Change what Accounts keeps for the other apps:** ten webhook addresses and two sign-in return addresses still point to the old places. They are data, so they move along unchanged. The Accounts manager has the list.
5. **Start the new pods** with the real keys, in the order of [FINAL-DEPLOYMENT.md](FINAL-DEPLOYMENT.md), steps 10 to 12: Accounts first, Payments only after the CTO's yes, Remind last.
6. Test through the new load balancer's own address. Among themselves the new apps already need each other then, while the public addresses still lead to the old servers.
   So `terraform/production/3-names` is switched on before: inside our network every `backend.<app>` leads to the new apps. While an app's name is on, webhooks to it fail, because
   apps refuse private addresses. Accounts repeats them for 72 hours. When the core is open, only the names of the second wave stay on (`only`).
7. Ask the old databases once more: did anybody write since the copy? (`copy-postgres.sh still`)
8. **Change the addresses** at Namecheap. The waiting time (TTL) was set to 60 seconds the day before.
9. Watch for an hour: errors, sign-ins, waiting messages. Razorpay: look in its dashboard whether the webhook is still on. It switches it off after 24 hours without an answer.

## The way back

| When | What we do | What is lost |
|---|---|---|
| Before step 8 | Stop the new pods, start the old programs | Nothing |
| After step 8, new version did not change the structure. **Nobody has tested this way,** so we repair forward if we can | Pause again, copy back into a **new, empty** database next to the old one, start the old programs with it, change the addresses back | Nothing |
| After step 8, structure changed | Old programs may refuse it (Payments, Waveform and Contacts say so). Then we repair forward | Nothing |

Never copy back over an old database. It is the last proof of what was there. Workers are special: an old worker doesn't know what the new one has already sent, and would send it again.

## What moves with the data and must not change

Without the same keys every number is right and people's data still can't be read. Programs copy them; nobody looks at them.

| Project | Names |
|---|---|
| Accounts | `ACCOUNTS_TOKEN_PEPPER`, `ACCOUNTS_ENCRYPTION_KEYRING`, `ACCOUNTS_JWT_PRIVATE_KEY`, and exactly the same name in `ACCOUNTS_JWT_KEY_ID`, or every sign-in from before stops working. It also starts without these three, so check that they are set: `ACCOUNTS_SITE_KEY` (as on the site), `ACCOUNTS_INTERNAL_TOKEN` (as in Apps), `ACCOUNTS_INTERFACES_INTERNAL_TOKEN` (as in Interfaces) |
| Organizations | `ORGANIZATIONS_SESSION_KEY` |
| Interfaces | `INTERFACES_SEAL_KEY` |
| Payments | `PAYMENTS_ENCRYPTION_KEY`. With a wrong one it still reports ready, so check it right after the start. Leave `PAYMENTS_POSTMARK_TOKEN` unset as today, or all old waiting emails go out at once |
| Hook | `HOOK_ENCRYPTION_KEYS`, `HOOK_ENCRYPTION_CURRENT_VERSION`, `HOOK_CURSOR_SIGNING_KEY`, `HOOK_APP_SECRET`, `HOOK_ACCOUNTS_WEBHOOK_SECRET` |
| Remind | `REMIND_ENCRYPTION_KEYRING`, `REMIND_ENCRYPTION_CURRENT_VERSION` |
| DM | `DM_DATA_KEY` |
| Waveform | `WAVEFORM_ENCRYPTION_KEY`, `WAVEFORM_IDEMPOTENCY_DIGEST_KEY` |
| Contacts | `CONTACTS_ENCRYPTION_KEY` (only sign-ins depend on it) |
| Browser | `SB_ENCRYPTION_KEY`, and the same `BROWSER_USE_API_KEY`, because people's browser profiles are in that account |
| Ring | the key that encrypts saved sign-ins |
| All others | Their managers have not named any yet. Ask before the practice |

## How each project's data moves

| Today | Projects | How |
|---|---|---|
| Postgres on the app's own server | Accounts, Organizations, Contacts, Interfaces, Payments, Write, Calc, Hook, Present | `move/`. Special points of each are in `move/README.md` |
| Postgres run by AWS (RDS) | Remind, DM, Briefcase, Commit, Extend, Waveform, Starter | The same tool |
| SQLite | Apps, Browser, Connect, Ring, Ting; Starter has a small one next to its Postgres | The project's own `move-data` |
| Files on the server | Interfaces, Calc, Present, Write, Stream | `move-data` to S3, with checksums. It needs the copied database, so it runs after it |
| Files in S3, copied to a new bucket in Mumbai | Briefcase, Browser | The files are copied under the same names. The old bucket stays, and the new app gets no right to change it |
| Other files in S3 | the rest | They stay in their bucket, and the new app gets access. Old and new worker must never run at the same time, because both delete |

Space Station is paused and doesn't move. The old servers are in the US, the new ones in Mumbai, so every copy travels far: it goes encrypted, and never over an open database port.

## Not tested
RDS itself, large databases, and the projects' own `move-data` (each project tests its own). The test of our tool: [tests/move/RESULTS.md](tests/move/RESULTS.md).
