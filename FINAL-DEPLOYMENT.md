# The final deployment, step by step

Last updated: 2026-12-26, 18:11 IST. For the CTO and the co-CTO. **Only the merges have begun (step 3). Nothing is live, and nothing else has been started.**
More about the data: [MOVE-PLAN.md](MOVE-PLAN.md). Names of servers and exact commands are in the private notes, because this repo is public.

**In one sentence:** we prepare everything while people keep working, then all 22 apps pause together, their data is copied and compared, and they start again in Mumbai. Extend may start later (step 14).

**The CTO's order (26 December):**
1. Merge everything into `main`. This has begun, and it deploys nothing.
2. Keep visitors off our pages: "We'll be back soon".
3. First the backends, then the websites.
4. Only at the end, new websites publish themselves again and visitors come back.

**How long the apps are off: about 4½ hours.** Payments, DM, Commit and Remind come back about half an hour later. This is an estimate; step 5 gives us a measured time. I suggest telling people "up to 6 hours".

**Going back:** until step 11 we can stop at any moment and start the old apps again. Nobody loses anything they saved.
**From step 11 on, people save new things in Mumbai, so from then on we repair and don't go back.** Nobody has tested a copy back to the old servers.

**The move doesn't wait for Extend (CTO, 26 December).** If Extend is on `main` with all tests green before the pause, it goes along with the others.
If not, it is stopped and copied together with them, its devices wait, and step 14 starts it on its own. The other 21 apps don't need it.

## The whole move on one page

**Before the pause: one working day, 6 to 8 hours. Nobody notices anything, and we can stop at any time.**

| Step | What | Who | Time |
|---|---|---|---|
| 1 | Do what can't wait | AWS manager, co-CTO, Websites manager | 1 hour |
| 2 | Finish AWS in Mumbai | AWS manager | 1 to 2 hours |
| 3 | Everything is in `main`; GitHub builds all images | app managers, co-CTO | 1 hour |
| 4 | Start the servers, store settings and keys | AWS manager, Websites manager; the CTO starts one command | 1 hour |
| 5 | Rehearsal with copies | AWS manager, infrastructure manager | 2 to 3 hours |

**The day itself, if we begin at 09:00**

| Clock | Step | What | Who | Time | Can we go back? |
|---|---|---|---|---|---|
| 09:00 | 6 | **The CTO says "go".** "We'll be back soon", then all old apps stop | co-CTO, AWS manager | 35 min | yes |
| 09:35 | 7 | Copy everything and compare every row | AWS manager | 40 min | yes |
| 10:15 | 8 | Put the data in place | AWS manager, infrastructure manager | 45 min | yes |
| 11:00 | 9 | Change what must be different in the copy | AWS manager, Accounts and Waveform managers | 15 min | yes |
| 11:15 | 10 | Start 17 apps (18 with Extend) and try each one | infrastructure manager, all app managers | 90 min | yes |
| 12:45 | 11 | **The CTO sees the results and says yes.** Backends, then websites, then the visitors come back | co-CTO, Websites manager | 45 min | only in the first minutes |
| 13:30 | 12 | Start Payments, DM, Commit and Remind | their managers | 30 min | no |
| 14:00 | 13 | Watch | all | 1 hour | one app at a time |
| later | 14 | Extend, if it wasn't ready in the morning | Extend manager, AWS manager, co-CTO | 1 hour | until its addresses change |

**The CTO is needed three times:** for one command in step 4, and on the day at 09:00 and at about 12:45.
**What can take longest:** repairs in step 10, and Briefcase's database in step 7, which AWS first has to restore from a fresh backup. If we aren't done after 12 hours, we decide: go on, or start the old apps.

**Where the times come from.** Measured on 26 December: the backup of everything took 20 minutes, and GitHub needed 4 to 12 minutes to build and test the image of one app on `main`.
In a test cluster a new app was live after about 2 minutes. The rest is estimated.

## What the CTO decides first
1. **When does the pause start?** I recommend a morning, so that a whole day is left if something goes wrong.
2. **One or two copies of each app?** I recommend one for the start, and two soon after for the apps that can. With one copy, an app can be away for up to two minutes when a server dies.
   Two of every app need larger servers, about $28 more a month (estimate).
3. **Linux packages in Apps:** may we connect their checker, which stays in the old region, to Mumbai? Until then nobody can upload one. Everything else in Apps works.
4. **The yes for step 11,** when they have seen the results of step 10.

## What is still missing before the pause can start
| What | Who |
|---|---|
| All 21 apps are in `main`. Not every one of these versions has passed all its tests there yet. Extend is still missing, but the move doesn't wait for it | app managers |
| 19 of 22 certificates still need their record at Namecheap (step 1). Extend also gets a new one, with its two addresses | co-CTO |
| Vercel: the 13 new projects exist (26 December). For the sign-in tables of step 2, six of the 13 project names still have to be confirmed. They are in another account, which the Websites manager may not read yet | CTO, then Websites manager |
| 15 page addresses must be added to their projects at Vercel, each with a certificate and one TXT record (step 1). Without that, visitors would get an error there | co-CTO says yes, then Websites manager |
| The way of copying is new (step 7): written and tested with made-up databases, not yet tried on AWS. The rehearsal is its first real test | AWS manager, infrastructure manager |
| The websites' keys must get from our store at AWS to Vercel. The program for it is ready and tested with made-up values, never with the real Vercel. The CTO starts it in step 4, because it hands keys to another company | CTO, AWS manager |
| The test of all apps together, with their final versions | system test |

## Before the pause: nobody notices anything

### Step 1. Do what can't wait
**Who:** AWS manager (copies), co-CTO (Namecheap, mail), Websites manager (Vercel). **Time:** 1 hour of work, spread until the day before the pause.

- **Stream:** copy its file with the rooms (`rooms.json`) into the private backup, **before anybody does anything else on that server.** Stream has no regular backup. We have a copy from 26 December, 07:22 IST, but the file has changed since.
- **Ring:** copy the files of its calls once more **before 27 December, 05:30 IST.** After that the old storage archives them.
- **Browser:** copy its new recordings from the evening of 27 December on, once a day. The old storage deletes them after two days.
- **Namecheap:** add the certificate records **before 29 December, 07:44 IST.** Two come later, as soon as AWS names them: Extend's new one and the one for the page.
- **Vercel:** add 15 page addresses to their projects, with their certificates: Accounts, Ting, the ten new websites and the three documentation sites. Each needs one TXT record at Namecheap. Visitors notice nothing, because the addresses still lead to the old servers.
- **The day before the pause:** set the waiting time (TTL) to 60 seconds for every address that we change in step 6 or 11. Prepare the lists "closed" and "open" for Namecheap, and one for the `backend.` addresses.
- **`docs.remind` gets an address of its own before step 11.** Today it follows `backend.remind`, and would lead to the new load balancer, which has nothing for it. Its new place at Vercel is known, so it can move as soon as its site is built.
- Somebody clicks on the link in AWS's mail about alarms. Without that no alarm arrives.

**Good when:** the copies have the same size and checksum, and AWS shows all certificates as issued.
**If it fails:** nothing is lost, because we only read and add. If Ring's date is missed, AWS needs up to 12 hours to bring a file back.

### Step 2. Finish AWS in Mumbai
**Who:** AWS manager; infrastructure manager reads each plan; co-CTO adds two records. **Time:** about 1 hour, and up to 1 more until AWS accepts the certificates.

In this order, because each part needs the one before:

1. **`1-base`:** buckets, rights, GitHub's right to upload images, and the certificate for the page "We'll be back soon" (`page_certificate`). It may only add things, apart from who may reach the cluster and which websites may use the file buckets.
2. **The co-CTO adds the two new certificate records** at Namecheap: Extend's and the page's.
3. **`5-functions`:** the two small programs for Briefcase's previews and Browser's videos. Their addresses then go into `1-base`.
4. **`6-sign-ins`:** the 13 sign-in tables. It needs the name of each project at Vercel, so the projects come first. The websites are built with the tables' names, so the tables must exist before step 4.
5. **`1-base` once more,** when AWS has accepted the certificates. **Then `2-cluster`,** with this computer's address and `back_soon_page`. No visitor sees that page before step 6.
6. **`7-helper`:** a small server in the old region that reads the seven old databases on Amazon RDS. It costs less than 1 cent an hour and goes away after the move.

**Good when:** a second plan shows no changes.
**If it fails:** nobody uses it yet. We repair it, or take it away again.

### Step 3. Everything is in `main`, and GitHub builds the images
**Who:** app managers merge; co-CTO sets the switch and starts the runs. **Time:** 15 minutes for the first app alone, then about 45 for the others.

**First the merges. They are done early and deploy nothing.** Each app's manager merges `next/pods` into `main` (steps in `MERGE.md`, private). From then on the commit on `main` counts.
- On `main`, GitHub builds the image, runs all backend tests with it, and then stops at the switch `SILICON_DEPLOYS`. Nothing reaches AWS.
  Checked on 26 December in the runs of seven apps: the sign-in to AWS, the upload and the release were skipped.
- No website may go live by its merge. The Websites manager switches that off first, for Accounts, Browser, Connect, Developers, Starter and Ting. Starter was the first: its new page was built and stayed hidden.
- `SILICON_DEPLOYS` stays unset until the CTO and the co-CTO start this deployment.

**Then the images, when the deployment begins:**
1. We protect `main` of this repo, and people from outside need our yes before their tests run. **Whoever runs `deploys/by_hand.py` must be allowed to push there,** or steps 8 and 10 stop. The sample app in step 5 proves it.
2. An admin of our GitHub organization sets the region (`SILICON_AWS_REGION`), the account number as a secret (`SILICON_AWS_ACCOUNT`) and then `SILICON_DEPLOYS` = `images`. That means: upload, but put nothing live.
3. In each app's repo, open the newest run of "Backend" on `main` and choose "Re-run all jobs". It builds and tests the image again and uploads it, 4 to 12 minutes per app, up to 20 at the same time.
   **Not tried yet:** whether a repeated run sees the new value of the switch. So one app goes first. If it doesn't, a small new commit on `main` starts a fresh run.
4. Some apps build no image when only texts changed, for example DM and Present. Then step 8 names the last commit with an image: `deploys/by_hand.py release dm@COMMIT`.

**Good when:** every app has its image in our image store, and all old apps and websites still run.
**If it fails:** `SILICON_DEPLOYS` = `off`. Nothing uses these images yet. One bad app is repaired on `main`; the others go on.

### Step 4. Start the servers, store the settings and keys
**Who:** AWS manager (servers, keys), CTO (one command), Websites manager (Vercel). **Time:** 1 hour.

- `argocd/install/setup.sh` starts the servers and Argo CD, the program that puts new versions live.
- A program copies today's settings and keys inside AWS into the new store. Nobody sees a value. It makes the few new ones and compares the names.
- **The CTO starts one command** that brings the websites' keys from that store to Vercel. Nobody sees them, but they pass through the memory of this Mac for a moment.
- Then the Websites manager puts the other settings of the websites into Vercel and builds all of them once more from `main`, still hidden. Among them is where each website finds its sign-in table. A website keeps the settings it was built with. After that nobody builds an old one again.
- **Vercel allows 100 builds a day, and a cancelled build counts too.** So the 13 new projects are connected to GitHub only now, right before their build. **On this day and the day before, as few pushes as possible** to the repos of Accounts, Ting, Browser, Starter and Developers.
- The three documentation sites need no backend and can move now.

**Good when:** four parts say "Healthy", no name is missing, and every website has a finished build. From now on we also pay for the servers.
**If it fails:** we remove them, and the costs stop.

### Step 5. Rehearsal
**Who:** AWS manager, infrastructure manager. **Time:** 2 to 3 hours.

1. **Sample app:** start it, open it, then pause it. Paused, its address must answer 503, **never 404.** Extend's devices delete their pairing after a 404.
   **"We'll be back soon":** ask the load balancer directly for all 23 page addresses. Each must answer 503 with the page. AWS doesn't say whether our kind of cluster allows this rule, so we try it here. If not, a tiny program shows the page.
2. **Databases:** copy all of them the new way (step 7) while people work, and compare every row. Measure how long AWS needs to restore Briefcase's.
3. **Files:** copy those of Briefcase, Browser and Ring to their new buckets now. In the pause we then only copy what changed. **Apps' files (10 GB) are the largest:** its server sends them into our backup storage, which took about 2 minutes on 26 December, and its pod in Mumbai fetches them there. Measure that second part.
4. **Inner addresses** (`terraform/production/3-names`): inside Mumbai the apps now find each other there. Everybody else still reaches the old servers.
5. **Practice copies** of Contacts, Accounts and Interfaces, without any real key and without Ting.
6. Clean up: delete the practice copies and their databases. Make the empty real ones with `move/new-databases.sh`.

**Good when:** every row is the same, and we have a measured time for the pause.
**If it fails:** there is no pause yet. We repair it and rehearse again.

## The pause: all apps are off

### Step 6. "We'll be back soon", then stop all old apps
**Who:** co-CTO (Namecheap, 5 minutes), then AWS manager (30 minutes, 20 of them waiting for recordings and calls).

**The CTO says "go".** From now on nobody releases anything the old way, because that would start an old app again.

**Only one person changes addresses at Namecheap, always as a whole list.** Two at once undo each other. The one-by-one command would delete an address first, and many computers then remember for an hour that it doesn't exist.
The way back is a list too, made fresh from what is there at that moment. **Never send an old saved list:** it would delete newer records, for example those of our certificates.

**First the visitors:** the co-CTO sends the list "closed" to Namecheap. All 23 page addresses (22 apps and Developers) then lead to the new load balancer, which shows "We'll be back soon" with 503.
After 2 to 5 minutes a script asks all 23. Only when each one shows the page, we stop the apps:

1. **Look first.** Payments: no payment or refund is running, and no bank transfer is under way. Connect: its program reads a fresh backup without an error. **All settings and keys are compared once more** with those of step 4, in case somebody changed one since.
2. **No new work:** Browser, Waveform and Ring take nothing new and finish what runs, at most 20 minutes.
3. **Everything that starts an old app by itself:** the backup timers. The AWS group that replaces Briefcase's server has been paused since 26 December; check that it still is.
4. **Remind, Commit, Payments and DM.** Remind's sender must stop before Ting, Accounts and Hook, or it gives up reminders.
5. **Extend, Stream, Starter, Briefcase, Calc, Connect, Present, Write, Apps, Interfaces,** then Browser, Waveform and Ring.
6. **Contacts, Organizations, Hook, Ting, and Accounts last.**

Every program is also switched off for a restart of its server. Apps, Browser, Connect and Ting make one last backup after the stop, and we move that one. Stream's file is copied again too.
**The old addresses may only say "away" (502 or 503) or nothing.** Never "OK": Razorpay would think its message arrived. Never "sign in", "not allowed" or "not found" (401, 403, 404), not even for a second: installed programs would throw away their sign-in, and Extend's devices their pairing.
**Extend's two addresses stay on its old server** until its real data is in place in Mumbai. With its program stopped, the web server there says 502, and Extend's devices just try again, for days if they must. So that web server keeps running.

**Good when:** no program is connected to any old database, and every old address says "away".
**If it fails:** start the old programs again, in the order of step 10, then send the way-back list for the pages to Namecheap. About 25 minutes.

### Step 7. Copy and compare
**Who:** AWS manager. **Time:** 40 minutes; databases and files run at the same time. The databases take a few minutes, but Briefcase's perhaps 25 (a guess, see step 5).

**The 16 old databases** (Extend's is among them, even if Extend starts later). No place reaches both sides, so the copy travels in two halves:
1. **Is anybody still connected?** (`move/all.sh connected`, on every old server). Only when it is nobody at all 16, we go on.
2. **Read each one where it is** (`all.sh take`): nine on their own servers, seven on Amazon RDS through the small helper. Each finished copy gets a seal and goes into our backup storage.
   Briefcase's own rules hide rows even from the main user. So AWS restores a second one from a fresh backup, and we read that. The live one stays as it is.
3. **Put them into Mumbai** (`move/pod.sh`, `all.sh put`): a pod fetches all 16 and compares every row. It writes nothing as long as one is missing, unfinished or damaged.
4. **Ask the old side once more** whether anybody wrote since (`all.sh still`).

**The rest:**
- **Files:** Briefcase, Browser and Ring, only what changed since step 5. Browser's recordings at the earliest 15 minutes after its stop.
- **Before step 8 changes anything:** Commit, Payments and Write do their own check on the copy.

**Good when:** "All 16 databases are copied and proven", nobody wrote since, the buckets have the same number and size of files, and the three checks are good.
**If it fails:** one difference is enough, and we don't go on. Copy that database again into a new, empty one. If it happens twice, we start the old apps and look for the reason in peace.

### Step 8. Put the data in place
**Who:** AWS manager; infrastructure manager reads the results. **Time:** 45 minutes, three apps at a time. Apps starts first, because it takes longest.

- `deploys/by_hand.py release <apps>` records the 21 apps, still off, and Extend if it goes along. The cluster brings each database to the new version.
- `move/send-files.sh <app>` brings the old files of 11 apps: their servers send them into our backup storage, and each app's pod fetches them there. These are Apps, Browser, Calc, Connect, Interfaces, Present, Ring, Starter, Stream, Ting and Write. Each app's own program compares every file and row.
- Briefcase reads every copied file and compares it with its database. Remind's script sets the rights of its database users.

**Good when:** it says "ITS DATA IS IN PLACE" for each of these 12 apps, and every new address answers 503.
**If it fails:** that app stays off, and its message says why. Repair it, then `deploys/by_hand.py again <app>`, and send the files again. The old side was only read.

### Step 9. Change what must be different in the copy
**Who:** AWS manager, with the lists of the Accounts and Waveform managers, who check the result. **Time:** 15 minutes.

- **Accounts:** the addresses to which it reports to other apps, and the return addresses for sign-ins. We change them and never remove them, or waiting messages are lost.
- **Waveform:** recordings that wait for Briefcase are kept longer, by the length of the pause.

**Good when:** the Accounts manager's list is done, line by line.
**If it fails:** the old data still has the old addresses. Correct the line, or go back as in step 6.

### Step 10. Start 17 apps and try each one
**Who:** infrastructure manager starts, each app's manager tries it. **Time:** 90 minutes: the first seven one after the other, the rest five at a time.

`deploys/by_hand.py start <app>`, in this order:
**Accounts, Organizations, Contacts, Apps, Interfaces, Ting, Hook, Briefcase, Starter, Stream, Ring, Browser, Calc, Connect, Present, Waveform, Write.** If Extend goes along, it comes after Stream.

- **Nobody opens a `backend.` address by name yet.** Ten of them don't exist before step 11, and a network that asks too early can remember "no such name" for up to an hour. Ask the load balancer directly (`curl --connect-to`).
- Try each app that way, with a test account: read something old, open something encrypted, save something new.
- **Payments, DM, Commit and Remind stay off,** because they charge or send by themselves.
- The websites can't be tried yet. They need the addresses of step 11.

**Good when:** `/readyz` is good, and each app's manager says yes.
**If it fails:** one app: `deploys/by_hand.py pause <app>`, repair, start again. Without Accounts nothing works: if it can't be repaired, we go back.
**All the way back:** pause all apps, wait until nothing runs in Mumbai, start the old ones, then send the way-back list for the pages. What we saved as a test is gone. A few emails and messages may arrive twice.

## The switch

### Step 11. Backends, then websites, then the visitors
**Who:** CTO says yes; co-CTO sends the lists; Websites manager puts the websites online. **Time:** 45 minutes.

1. Ask every old database once more whether anybody wrote since the copy.
2. **The CTO says yes.** With the next line installed programs come back and save new things, so this is the last moment to go back without losing anything.
3. **Backends:** send the list that points the `backend.` addresses to Mumbai (not Extend's two), and Stream's own one. Each must answer; the four that are still off say 503.
4. **Websites:** put the finished builds online at Vercel, Accounts first, then in the order of the Websites manager. Visitors still see "We'll be back soon". We open each website directly at Vercel and sign in once.
5. If Extend goes along: when these work, change **its two addresses last.** Once a device has talked to the new Extend, there is no way back for it. If it doesn't, leave both alone.
6. Switch the inner addresses off. Then one real message from Accounts must reach another app.
7. **At the very end:** new websites may publish themselves again. Then the co-CTO sends the list "open", and the visitors come back. Payments, DM, Commit and Remind keep the page until step 12, and Extend until step 14.

**Good when:** every address answers from Mumbai or Vercel, and a person can sign in on each website.
**If it fails:** one app: its page stays on "We'll be back soon" while we repair it, and the others open. All of them: only in the first minutes, before anybody saved something, we go back. Pause the new apps, start the old ones, then the way-back lists and the old websites.

### Step 12. Start the last four apps
**Who:** infrastructure manager starts; the managers of the four apps try them. **Time:** 30 minutes.

1. **Payments:** somebody who was signed in before still gets in, and its log names no value that can't be opened. Otherwise stop it at once. Then compare every day of the pause with Razorpay, and look there: is the webhook on?
2. **DM and Remind:** register their types of messages at Ting first.
3. Start **DM**, then **Commit**, and **Remind** last. Each page opens when its app works.

**Good when:** one real message arrives, once.
**If it fails:** `deploys/by_hand.py pause` for the one that makes trouble. The others go on. **None of the four ever goes back to its old server** once it has charged or sent something, or the same thing happens twice.

### Step 13. Watch for an hour
**Who:** all managers. **Time:** 1 hour.

Errors, sign-ins, waiting messages. Switch on the two alarms of the load balancer. Leave `SILICON_DEPLOYS` at `images`.

**Good when:** an hour passes without a new kind of error.
**If one app fails:** `deploys/by_hand.py back <app> <version>`, or repair it and `release` again.

### Step 14. Extend on its own, if it wasn't ready for the pause
**Who:** infrastructure manager starts, Extend manager tries it, AWS manager checks the data, co-CTO sends the list. **Time:** 1 hour.

**When:** any time after step 11, **at most two days after the stop.** Its manager read the code of every released version: while the address answers 502 or 503, devices keep their pairing and try again at least once a minute.
But Accounts reports signed-out and deleted people to it for only 72 hours, and pairings that nobody uses go on running out while it is off.
**First:** Extend is in `main` with all tests green, and its image is in our image store (step 3). Its certificate, sign-in table and settings were made with the others in steps 2 and 4.

1. **Data:** ask its old database whether anybody wrote since step 7 (`move/copy-postgres.sh still`). If somebody did, copy it once more into a new, empty database.
2. **Pairings that ran out during the pause** would end within seconds of the start. Count them on the copy. One line can give all pairings the time of the pause back; the co-CTO decides that. The same goes for step 9, if Extend goes along.
3. `deploys/by_hand.py release extend`, then `start extend`. No address leads there yet, so ask the load balancer directly, as in step 10. The new database must hold as many paired devices as the old one.
4. The co-CTO sends the list with **Extend's two addresses.** A device that was paired before must come back online by itself, within about a minute and a half once it knows the new address.
5. Put its new website online and sign in once. Then its page opens for visitors.
6. If more than 72 hours have passed: Accounts sends its failed reports to Extend once more.

**Good when:** an old pairing works again, and a new one too.
**If it fails before point 4:** `deploys/by_hand.py pause extend` and repair. The devices keep waiting, and nothing is lost.
**After point 4 we only repair.** The old server never starts again on its old data: it wouldn't know new pairings, and those devices would lose them.

## If something goes wrong
- **An app must stop at once:** `kubectl -n <app> scale deployment --all --replicas=0`. Then `deploys/by_hand.py pause <app>`, so that it stays off.
- **The pause gets too long:** after 24 hours Razorpay switches off its webhook, and Silicons must read their conversations in DM again. **So after 12 hours at the latest we decide: go on, or start the old apps.**
- **Never** run the old and the new server of an app at the same time.
- **Extend:** once a device has talked to the new server, the old one must never start on its old data, or that device loses its pairing.

## Afterwards
- **The tools of the move** go away: `move/pod.sh away`, `terraform destroy` in `7-helper`, Briefcase's restored database, and the copies in the backup storage after two weeks.
- **New versions** go out with `deploys/by_hand.py release <app>` at first. For "merge and it is live by itself", somebody makes two GitHub Apps and one key ([DEPLOYS.md](DEPLOYS.md), "Keys"). That takes about a quarter of an hour, and can wait.
- **The page "We'll be back soon",** when Extend runs too: `back_soon_page` off, `argocd/install/setup.sh` once more, then `kubectl -n platform delete ingress back-soon`. Its certificate is free and stays.
- **Two copies** for the apps that can do it, if the CTO says yes.
- **The checker for Linux packages,** if the CTO says yes: `terraform/production/4-checker`, one way back and one firewall rule on the old side, then its address in `2-cluster`.
  Test it with the largest package (180 MB): it must be done within 100 seconds. Way back: `terraform destroy` in that folder.
- **The old servers stay untouched** for two weeks. Then the CTO sees the list with prices, and only their yes removes anything.
