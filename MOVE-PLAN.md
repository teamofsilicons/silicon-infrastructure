# Moving without losing data

Last updated: 2026-12-26. A plan only: nothing here has been started. The steps for everybody are in the co-CTO's plan `GOING-LIVE.md`; this page is about the data.

## The three promises

1. **The old side is only read.** We copy, and never move or delete. Old servers and databases stay as the way back.
2. **Nobody writes in two places.** The old programs stop before the last copy starts.
3. **No switch without proof.** `move/copy-postgres.sh` compares every row, counter and rule. One difference stops the move.

## Practice, while the live apps keep running

1. Copy each database into `<app>_practice` on the new server (`move/README.md`). The tool looks at one frozen moment, so the comparison is exact although people work.
2. Start the pods in **practice mode**. A copy contains real messages, reminders, webhooks and payments that wait to be sent, and some workers delete files. So practice pods have no way out except to
   other practice pods, their own buckets, stand-ins instead of keys for Ting, push, email, payments and providers, and no workers or timed jobs.
3. Run `migrate` and the app's own `move-data`. Sign in, read old data, save something new, open an old file, open one encrypted record.
4. Write down how long everything took. That is the length of the pause.

## The pause: all apps at once

All last copies come from the same pause, because apps remember how far they have read each other. Organizations, for example, keeps its place in Accounts' list of events.

1. **Stop** all old programs, workers, timers and backup timers. Let long requests finish first (Waveform: 10 minutes). Calc's backup timer would start Calc again, so it stops first.
2. **Copy and compare** all Postgres databases with `move/all.sh`. It starts only when nobody is connected any more. Meanwhile `move-data` for SQLite and files.
3. Each app's `migrate`, then its rights file if it has one. Check the rights with the tool.
4. **Start the new pods,** first Accounts, then Organizations, Contacts and Ting, then all others, with the real keys. Hook after Ting.
5. Test through the new load balancer's own address.
6. Ask the old databases once more: did anybody write since the copy? (`copy-postgres.sh still`)
7. **Change the addresses** at Namecheap. The waiting time (TTL) was set to 60 seconds the day before.
8. Watch for an hour: errors, sign-ins, waiting messages. Razorpay: look in its dashboard whether the webhook is still on. It switches it off after 24 hours without an answer.

## The way back

| When | What we do | What is lost |
|---|---|---|
| Before step 7 | Stop the new pods, start the old programs | Nothing |
| After step 7, new version did not change the structure | Pause again, copy back into a **new, empty** database next to the old one, start the old programs with it, change the addresses back | Nothing |
| After step 7, structure changed | Old programs may refuse it (Payments, Waveform and Contacts say so). Then we repair forward | Nothing |

Never copy back over an old database. It is the last proof of what was there. Workers are special: an old worker doesn't know what the new one has already sent, and would send it again.

## What moves with the data and must not change

Without the same keys every number is right and people's data still can't be read. Programs copy them; nobody looks at them.

| Project | Names |
|---|---|
| Accounts | `ACCOUNTS_TOKEN_PEPPER`, `ACCOUNTS_ENCRYPTION_KEYRING`, `ACCOUNTS_JWT_PRIVATE_KEY`, `ACCOUNTS_JWT_KEY_ID` |
| Organizations | `ORGANIZATIONS_SESSION_KEY` |
| Interfaces | `INTERFACES_SEAL_KEY` |
| Payments | `PAYMENTS_ENCRYPTION_KEY` |
| Hook | `HOOK_ENCRYPTION_KEYS`, `HOOK_ENCRYPTION_CURRENT_VERSION`, `HOOK_CURSOR_SIGNING_KEY`, `HOOK_APP_SECRET`, `HOOK_ACCOUNTS_WEBHOOK_SECRET` |
| Remind | `REMIND_ENCRYPTION_KEYRING`, `REMIND_ENCRYPTION_CURRENT_VERSION` |
| DM | `DM_DATA_KEY` |
| Waveform | `WAVEFORM_ENCRYPTION_KEY`, `WAVEFORM_IDEMPOTENCY_DIGEST_KEY` |
| All others | Their managers have not named any yet. Ask before the practice |

## How each project's data moves

| Today | Projects | How |
|---|---|---|
| Postgres on the app's own server | Accounts, Organizations, Interfaces, Payments, Write, Waveform, Calc, Hook | `move/`. Special points of each are in `move/README.md` |
| Postgres run by AWS (RDS) | Remind, DM, Briefcase | The same tool |
| Not told yet | Commit, Contacts, Present, Extend | The AWS manager's list decides |
| SQLite | Apps, Browser, Connect, Ring, Starter, Ting | The project's own `move-data` |
| Files on the server | Interfaces, Calc, Present, Write, Stream | `move-data` to S3, with checksums. It needs the copied database, so it runs after it |
| Files in S3 | Briefcase and others | They stay in their bucket, and the new app gets access. Old and new worker must never run at the same time, because both delete |

Space Station is paused and doesn't move. The old servers are in the US, the new ones in Mumbai, so every copy travels far: it goes encrypted, and never over an open database port.

## Not tested
RDS itself, large databases, and the projects' own `move-data` (each project tests its own). The test of our tool: [tests/move/RESULTS.md](tests/move/RESULTS.md).
