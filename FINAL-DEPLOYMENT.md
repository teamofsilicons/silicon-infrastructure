# The final deployment, step by step

Last updated: 2026-12-26, 18:49 IST. For the CTO and the co-CTO.

**The CTO gave the go on the evening of 26 December. The move is running.** The clock times below were made for a morning; tonight only the order counts. Six things are different:
1. **All 22 apps stop in one go.** The two waves count only for opening. The others follow in the same night.
2. **No separate rehearsal.** Nobody writes any more, so the copy made now is the real one. If a step fails, we empty the new database and repeat it.
3. **We don't go back to the old apps** (CTO). What only prepares that is left out. The old databases, files and sealed copies still stay untouched until everything is proven.
4. **The core doesn't wait for the second wave's `migrate`.** It waits only until all their databases and files are read completely, sealed and proven readable. If one of them then makes trouble in Mumbai, that app stays closed longer, but nothing is lost.
5. **All `backend.` addresses change together with the core's,** apart from Extend's two. Some of the old ones answer "retired" (410) today. **Before Accounts starts, each of them must answer 503 inside the cluster (step 9), and before the core opens also outside, never 410.** Then Accounts keeps its messages for the closed apps.
6. **Step 11 still needs its own yes from the CTO,** because Payments then charges cards again.

More about the data: [MOVE-PLAN.md](MOVE-PLAN.md). Names of servers and exact commands are in the private notes, because this repo is public.

**In one sentence:** we prepare everything while people keep working, then all 22 apps pause, their data is copied and compared, and they come back in Mumbai in two waves: first the core, then the others.

**The CTO's orders (26 December):**
1. Merge everything into `main`. That deploys nothing.
2. Keep visitors off our pages: "We'll be back soon".
3. First the backends, then the websites. Only at the end, visitors come back.
4. **The core goes live first, because everything depends on it.**

| Wave | Apps | Off for about |
|---|---|---|
| **1, the core** | Accounts, Interfaces, Payments, Apps, Contacts, Organizations, Ting, Stream, and the website Developers | **2½ hours** |
| **2, the others** | Hook, Briefcase, Starter, Ring, Browser, Calc, Connect, Present, Waveform, Write, and Extend if it's ready | **4 hours** |
| 2, the last three | DM, Commit, Remind: they send by themselves | 4½ hours |

These times are estimates; step 5 measures them. I suggest telling people "up to 6 hours".
**The core can run alone:** in their code, the eight apps call only each other. So an app of the second wave that isn't back yet stops nobody in the core.
**The second wave closes half an hour before the core.** Its running calls and recordings may take 20 minutes to end, and the core needn't be off for that.

## What the first wave means for going back

- **Until the CTO's yes (about 11:10) we can go back completely.** We start the old apps again, and nobody loses anything they saved.
- **From that yes on, there is no way back for all.** People save new things in the new Accounts, and Payments charges again. The old servers know nothing of that.
- **That counts for the second wave too, although it's still off.** Its old apps ask the old Accounts, and some can't talk to the new one at all. So we repair it in Mumbai, however long that takes. In the worst case one app stays closed for hours or days while the others run.
- **So the core opens only when the second wave's data is in Mumbai too, complete and compared,** and each of its databases has been brought to the new version. Then nothing can be lost any more; what can still fail is only a program.
- **The rehearsal makes this risk small:** there we do the same with a copy of every app's real data.

**The move doesn't wait for Extend (CTO, 26 December).** If Extend is on `main` with all tests green before the pause, it comes back in the second wave.
If not, it is stopped and copied with the others, its devices wait, and step 14 starts it on its own. No other app needs it.

## The whole move on one page

**Before the pause: one working day, 6 to 8 hours. Nobody notices anything, and we can stop at any time.**

| Step | What | Who | Time |
|---|---|---|---|
| 1 | Do what can't wait | AWS manager, co-CTO, Websites manager | 1 hour |
| 2 | Finish AWS in Mumbai | AWS manager | 1 to 2 hours |
| 3 | Everything is in `main`; GitHub builds all images | app managers, co-CTO | 1 hour |
| 4 | Start the servers, store settings and keys | AWS manager, Websites manager; the CTO starts one command | 1 hour |
| 5 | Rehearsal with copies, the core first | AWS manager, infrastructure manager | 3 to 4 hours |

**The day itself, if we begin at 09:00**

| Clock | Step | The core (wave 1) | The others (wave 2) | Can we go back? |
|---|---|---|---|---|
| 09:00 | 6 | People still work | **The CTO says "go".** Pages closed, apps finish and stop, 30 min | yes |
| 09:30 | 6 | **Pages closed, apps stop,** 15 min | Read the old databases | yes |
| 09:45 | 7 | Copy and compare, 15 min | Copy and compare, 40 min | yes |
| 10:00 | 8, 9 | Put the data in place, change the addresses in Accounts, 25 min | | yes |
| 10:25 | 10 | Start 7 apps and try each one, 45 min | Put the data in place, 45 min | yes |
| 11:10 | 11 | **The CTO sees the results and says yes.** Backends, Payments, websites, visitors, 40 min | Data must be complete and compared **before** this | **no more, from here on** |
| **11:50** | 12 | **The core is open** | Start 10 apps and try each one, 45 min | |
| 12:35 | 12 | | Backends, websites, visitors, 30 min | one app at a time |
| **13:05** | 12 | | **Open.** Then DM, Commit and Remind, 25 min | |
| **13:30** | 13 | **All apps are open.** We watch for an hour | | |
| later | 14 | | Extend, if it wasn't ready, 1 hour | until its addresses change |

**Who:** co-CTO (addresses), AWS manager (stop and copy), infrastructure manager (start), Websites manager (websites), each app's manager (tries the app).
**The CTO is needed three times:** for one command in step 4, and on the day at 09:00 and at about 11:10. That second yes counts for both waves.
**What can take longer:** repairs in steps 10 and 12, and Briefcase's database in step 7, which AWS first has to restore from a fresh backup. If Briefcase takes longer, the core waits for it at 11:10.
**If the core isn't open after 12 hours,** we decide: go on, or start the old apps.

**Where the times come from.** Measured on 26 December: the backup of everything took 20 minutes, and GitHub needed 4 to 12 minutes to build and test the image of one app on `main`.
In a test cluster a new app was live after about 2 minutes. The rest is estimated.

## What the CTO decides first
1. **When does the pause start?** I recommend a morning, so that a whole day is left if something goes wrong.
2. **One or two copies of each app?** I recommend one for the start, and two soon after for the apps that can. With one copy, an app can be away for up to two minutes when a server dies.
   Two of every app need larger servers, about $28 more a month (estimate).
3. **Linux packages in Apps:** may we connect their checker, which stays in the old region, to Mumbai? Until then nobody can upload one. Everything else in Apps works.
4. **The yes for step 11,** when they have seen the core running and the second wave's data compared. It is the last moment to go back.

## What is still missing before the pause can start
| What | Who |
|---|---|
| All 21 apps are in `main`. Not every one of these versions has passed all its tests there yet. Extend is still missing, but the move doesn't wait for it | app managers |
| 19 of 22 certificates still need their record at Namecheap (step 1). Extend also gets a new one, with its two addresses | co-CTO |
| For the sign-in tables of step 2, six of the 13 project names at Vercel still have to be confirmed. They are in another account, which the Websites manager may not read yet | CTO, then Websites manager |
| 15 page addresses were added to their projects at Vercel on 26 December; the redirect `developer.accounts` is missing, and Browser's certificate has expired. Now each address needs **two TXT records**: a proof for Vercel, then one for the certificate. Together 33, of which 14 for the core. Without them, visitors would get an error there | co-CTO, Websites manager |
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
- **Vercel:** 16 page addresses get their certificates early, and Browser a new one: 33 TXT records at Namecheap, the 14 of the core first. The list is in `WEBSITES.md`, "Addresses for Vercel". Visitors notice nothing, because the addresses still lead to the old servers.
- **The day before the pause:** set the waiting time (TTL) to 60 seconds for every address that we change in step 6 or 11. Prepare the lists "closed" and "open" for Namecheap, and one for the `backend.` addresses.
- **`docs.remind` gets an address of its own before step 12.** Today it follows `backend.remind`, and would lead to the new load balancer, which has nothing for it. Its new place at Vercel is known, so it can move as soon as its site is built.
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
   It also makes a small zone for **Stream's own certificate.** The co-CTO adds one CNAME (`_acme-challenge.quic.stream`) and four NS records (`certs`) at Namecheap. Without them, Stream's server can't start.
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
   **The core goes first.** Not tried yet: whether a repeated run sees the new value of the switch. So Payments begins alone. If it doesn't, a small new commit on `main` starts a fresh run.
4. Some apps build no image when only texts changed, for example DM and Present. Then step 8 names the last commit with an image: `deploys/by_hand.py release dm@COMMIT`.

**Good when:** every app has its image in our image store, and all old apps and websites still run.
**If it fails:** `SILICON_DEPLOYS` = `off`. Nothing uses these images yet. One bad app is repaired on `main`; the others go on.

### Step 4. Start the servers, store the settings and keys
**Who:** AWS manager (servers, keys), CTO (one command), Websites manager (Vercel). **Time:** 1 hour.

- `argocd/install/setup.sh` starts the servers and Argo CD, the program that puts new versions live.
- A program copies today's settings and keys inside AWS into the new store. Nobody sees a value. It makes the few new ones and compares the names.
- **The CTO starts one command** that brings the websites' keys from that store to Vercel. Nobody sees them, but they pass through the memory of this Mac for a moment.
- Then the Websites manager puts the other settings of the websites into Vercel and builds all of them once more from `main`, still hidden. Among them is where each website finds its sign-in table. A website keeps the settings it was built with. After that nobody builds an old one again.
- **Vercel allows 100 builds a day, and a cancelled build counts too.** Builds for branches are off since 26 December, so only pushes to `main` count. The 13 new projects are connected to GitHub only now, right before their build. **On this day and the day before, as few pushes to `main` as possible** in Accounts, Ting, Browser, Starter and Developers.
- The three documentation sites need no backend and can move now.

**Good when:** four parts say "Healthy", no name is missing, and every website has a finished build. From now on we also pay for the servers.
**If it fails:** we remove them, and the costs stop.

### Step 5. Rehearsal
**Who:** infrastructure manager and AWS manager. **Time:** 3 to 4 hours, in the same order as on the day. Every part is measured.

The live apps, their servers and databases are only read. Before we read a database on an app's own server, we look whether its disk has room for the copy. For Briefcase we take the newest automatic backup, because a fresh one could hold up the live app for some seconds.

1. **Sample app:** start it, open it, then pause it. Paused, its address must answer 503, **never 404.** Extend's devices delete their pairing after a 404.
2. **"We'll be back soon":** ask the load balancer directly for all 23 page addresses. Each must answer 503 with the page. AWS doesn't say whether our kind of cluster allows this rule, so we try it here. If not, a tiny program shows the page.
3. **Stream's own entrance:** does AWS make the load balancer for UDP, and do packets arrive through it (`tests/udp-entrance.sh`)? Nobody has tried that with our kind of cluster yet.
4. **Contacts first and alone,** because it's small: read it, send it, put it into Mumbai, compare every row. This is the first real test of the new way (step 7).
5. **The rest of the core:** its other four databases, and the files of Apps, Interfaces, Ting and Stream. Apps' files (10 GB) are the largest: its server sends them into our backup storage, which took about 2 minutes on 26 December, and its pod fetches them there.
6. **The others:** their eleven databases, and all files of Briefcase, Browser and Ring into their new buckets. In the pause we then only copy what changed. Measure how long AWS needs to restore Briefcase's database.
7. **The new version of every app** changes its copied database (`migrate`), and the apps with files check each one. That shows early whether real data makes trouble, above all for the second wave.
8. **Practice copies** of Contacts, Accounts and Interfaces run, without any real key and without Ting. For that, inside Mumbai the apps find each other by inner addresses (`terraform/production/3-names`). Everybody else still reaches the old servers.
9. Clean up: delete the practice copies and their databases. Make the empty real ones with `move/new-databases.sh`.

**Good when:** every row is the same, `migrate` worked for every app, and we have a measured time for both waves.
**If it fails:** there is no pause yet. We repair it and rehearse again.

## The pause

### Step 6. "We'll be back soon", then stop all old apps
**Who:** co-CTO (Namecheap), AWS manager (stop). **Time:** 30 minutes for the others, then 15 for the core.

**The CTO says "go".** From now on nobody releases anything the old way, because that would start an old app again.

**Only one person changes addresses at Namecheap, always as a whole list.** Two at once undo each other. The one-by-one command would delete an address first, and many computers then remember for an hour that it doesn't exist.
The way back is a list too, made fresh from what is there at that moment. **Never send an old saved list:** it would delete newer records, for example those of our certificates.

**09:00, the others.** The co-CTO sends the list "closed" for these 14 pages. They then lead to the new load balancer, which shows "We'll be back soon" with 503. After 2 to 5 minutes a script asks all 14. Only when each one shows the page, we stop their apps:

1. **Look first.** Connect: its program reads a fresh backup without an error. **The settings and keys of all 22 apps are compared once more** with those of step 4, in case somebody changed one since.
2. **No new work:** Browser, Waveform and Ring take nothing new and finish what runs, at most 20 minutes.
3. **Everything that starts an old app by itself:** the backup timers. The AWS group that replaces Briefcase's server has been paused since 26 December; check that it still is.
4. **Remind, Commit and DM.** Remind's sender must stop before Ting, Accounts and Hook, or it gives up reminders.
5. **Extend, Starter, Briefcase, Calc, Connect, Present, Write,** then Browser, Waveform and Ring, and Hook last.

**09:30, the core,** when all of the others are off. The co-CTO sends "closed" for its nine pages (with Developers). When all nine show the page:

6. **Payments:** no payment or refund is running, and no bank transfer is under way. Then stop it.
7. **Apps, Stream, Interfaces, Contacts, Organizations, Ting, and Accounts last.**

Every program is also switched off for a restart of its server. Apps, Browser, Connect and Ting make one last backup after the stop, and we move that one. Stream's file is copied again too.
**The old addresses may only say "away" (502 or 503) or nothing.** Never "OK": Razorpay would think its message arrived. Never "sign in", "not allowed" or "not found" (401, 403, 404), not even for a second: installed programs would throw away their sign-in, and Extend's devices their pairing.
**Extend's two addresses stay on its old server** until its real data is in place in Mumbai. With its program stopped, the web server there says 502, and Extend's devices just try again, for days if they must. So that web server keeps running.

**Good when:** no program is connected to any old database, and every old address says "away".
**If it fails:** start the old programs again, Accounts first and the core before the others, then send the way-back list for the pages to Namecheap. About 25 minutes.

### Step 7. Copy and compare
**Who:** AWS manager. **Time:** 15 minutes for the core, 40 for the others; both run at the same time, the core always first.
The databases take a few minutes, but Briefcase's perhaps 25 (a guess, see step 5).

**The 16 old databases** (5 of the core; 11 of the others, and Extend's is among them even if it starts later). No place reaches both sides, so the copy travels in two halves:
1. **Is anybody still connected?** (`move/all.sh connected`, on every old server). Only when it is nobody, we go on: for the others after 09:30, for the core after 09:45.
2. **Read each one where it is** (`all.sh take`): nine on their own servers, seven on Amazon RDS through the small helper. Each finished copy gets a seal and goes into our backup storage.
   Briefcase's own rules hide rows even from the main user. So AWS restores a second one from a fresh backup, and we read that. The live one stays as it is.
3. **Put them into Mumbai** (`move/pod.sh`, then `all.sh put` with `ONLY=core`, later with `ONLY=others`): a pod fetches the copies and compares every row. It writes nothing as long as one of that wave is missing, unfinished or damaged.
4. **Ask the old side once more** whether anybody wrote since (`all.sh still`).

**The rest:**
- **Files of Briefcase, Browser and Ring:** only what changed since step 5. Browser's recordings at the earliest 15 minutes after its stop.
- **Before step 8 changes anything:** Payments does its own check on the copy, and in the second wave Commit and Write.

**Good when:** "All 5 databases are copied and proven", then the same for the other 11, nobody wrote since, the buckets have the same number and size of files, and the three checks are good.
**If it fails:** one difference is enough, and we don't go on. Copy that database again into a new, empty one. If it happens twice, we start the old apps and look for the reason in peace.

### Step 8. Put the data in place
**Who:** AWS manager; infrastructure manager reads the results. **Time:** 25 minutes for the core, then 45 for the others, three apps at a time.

- `deploys/by_hand.py release <apps>` records the apps of that wave, still off. The cluster brings each database to the new version. **Extend is recorded only if it goes along.**
- `move/send-files.sh <app>` brings the old files: the old servers send them into our backup storage, and each app's pod fetches them there. Each app's own program compares every file and row.
  **Core:** Apps first, because it takes longest, then Interfaces, Stream and Ting. **Others:** Browser, Calc, Connect, Present, Ring, Starter and Write.
- Briefcase reads every copied file and compares it with its database. Remind's script sets the rights of its database users.

**Good when:** it says "ITS DATA IS IN PLACE" for each app with files (4 in the core, 8 in the second wave), every `migrate` has ended well, and every new address answers 503.
**If it fails:** that app stays off, and its message says why. Repair it, then `deploys/by_hand.py again <app>`, and send the files again. The old side was only read.

### Step 9. Change what must be different in the copy
**Who:** AWS manager runs the lines that each app's manager wrote; that manager checks the result. **Time:** 10 minutes, inside the times of step 8.

- **Core, before Accounts starts:** the addresses to which Accounts reports to other apps, and the return addresses for sign-ins. We change them and never remove them, or waiting messages are lost.
- **Others, before they start:** Waveform's recordings that wait for Briefcase are kept longer, by the length of the pause. **Extend's unused pairings get the time of the pause back** (co-CTO, 26 December).

**Good when:** the Accounts manager's list is done, line by line.
**If it fails:** the old data still has the old addresses. Correct the line, or go back as in step 6.

### Step 10. Start the core and try each app
**Who:** infrastructure manager starts, each app's manager tries it. **Time:** 45 minutes, one after the other. Meanwhile the AWS manager puts the second wave's data in place (step 8).

`deploys/by_hand.py start <app>`, in this order: **Accounts, Organizations, Contacts, Apps, Interfaces, Ting, Stream.**

- **Nobody opens a `backend.` address by name yet.** Many of them don't exist before step 11, and a network that asks too early can remember "no such name" for up to an hour. Ask the load balancer directly (`curl --connect-to`).
- Try each app that way, with a test account: read something old, open something encrypted, save something new.
- **Payments stays off until the CTO's yes,** although it belongs to the core. It charges cards by itself as soon as it runs. If we went back after that, the old one would charge the same things again. Its database is copied, brought to the new version and checked by then, so its start takes only minutes.
- The websites can't be tried yet. They need the addresses of step 11.

**Good when:** `/readyz` is good, and each app's manager says yes.
**If it fails:** one app: `deploys/by_hand.py pause <app>`, repair, start again. Without Accounts nothing works: if it can't be repaired, we go back.
**All the way back:** pause all apps, wait until nothing runs in Mumbai, start the old ones, then send the way-back list for the pages. What we saved as a test is gone. A few emails and messages may arrive twice.

## The core opens

### Step 11. The CTO's yes, then backends, Payments, websites and visitors of the core
**Who:** CTO says yes; co-CTO sends the lists; infrastructure manager starts Payments; Websites manager puts the websites online. **Time:** 40 minutes.

1. **Look, before anybody asks the CTO:**
   - All 16 old databases: did anybody write since the copy? It must be nobody.
   - **The second wave's data is complete in Mumbai:** all databases and files compared, every `migrate` ended well. Only Extend's new version may be missing, if it comes later.
   - The seven started apps are good.
2. **The CTO says yes.** This is the last moment to go back.
3. **Backends:** send the list with the core's eight addresses (`--only core`), and Stream's own one for UDP (`quic.stream`). Each must answer; Payments still says 503.
4. **The inner addresses of the core lead to the public load balancer** (`open` in `terraform/production/3-names` names the core's eight). Until then no other app can report anything to them. Don't delete these names now: our servers would remember "no such address" for up to 15 minutes. Then one real message from Accounts must reach another app of the core.
5. **Payments starts.** Somebody who was signed in before still gets in, and its log names no value that can't be opened. Otherwise stop it at once. Then compare every day of the pause with Razorpay, and look there: is the webhook on?
6. **Websites:** put the nine finished builds online at Vercel, Accounts first. Visitors still see "We'll be back soon". We open each website directly at Vercel and sign in once.
7. **The co-CTO sends the list "open" for the core,** and the visitors come back. If Payments isn't good yet, its page stays closed and the other eight open.

**Good when:** every address of the core answers from Mumbai or Vercel, and a person can sign in on each website.
**If it fails:** one app: its page stays on "We'll be back soon" while we repair it, and the others open. All of them: only in the first minutes, before Payments has started and before anybody saved something, we can still go back. Pause the new apps, start the old ones, then the way-back lists and the old websites.

## The others open

### Step 12. Start the second wave, then open it
**Who:** infrastructure manager starts, each app's manager tries it, co-CTO sends the lists, Websites manager puts the websites online. **Time:** 45 minutes to start and try, 30 to open, 25 for the last three.

1. **Start and try,** five at a time, as in step 10: **Hook, Briefcase, Starter, Ring, Browser, Calc, Connect, Present, Waveform, Write.** If Extend goes along, it comes with them.
2. **Backends:** the list for these apps. DM, Commit and Remind are in it too and still say 503. `docs.remind` must have its own address before that (step 1).
   If Extend goes along, change **its two addresses last.** Once a device has talked to the new Extend, there is no way back for it. If it doesn't, leave both alone.
3. **Add each of these apps to `open`** in `terraform/production/3-names` as soon as its public address has changed. The inner addresses go off completely (`terraform destroy`) in a quiet hour later.
4. **Websites** online, sign in once on each, then the list "open". An app that isn't good keeps its page, and the others open without it.
5. **DM and Remind** register their types of messages at Ting. Then start **DM**, then **Commit**, and **Remind** last. Each page opens when its app works.
6. **At the very end** new websites may publish themselves again.

**Good when:** a person can sign in on each website, and one real message arrives through DM and one through Remind, each only once.
**If it fails:** `deploys/by_hand.py pause` for the one that makes trouble, and its page stays closed. The others go on. **No app goes back to its old server any more:** it would ask the old Accounts, and DM, Commit and Remind would send the same things twice.

### Step 13. Watch for an hour
**Who:** all managers. **Time:** 1 hour.

Errors, sign-ins, waiting messages. Switch on the two alarms of the load balancer. Leave `SILICON_DEPLOYS` at `images`.

**Good when:** an hour passes without a new kind of error.
**If one app fails:** `deploys/by_hand.py back <app> <version>`, or repair it and `release` again.

### Step 14. Extend on its own, if it wasn't ready for the pause
**Who:** infrastructure manager starts, Extend manager tries it, AWS manager checks the data, co-CTO sends the list. **Time:** 1 hour.

**When:** any time after step 12, **at most two days after the stop.** Its manager read the code of every released version: while the address answers 502 or 503, devices keep their pairing and try again at least once a minute.
But Accounts reports signed-out and deleted people to it for only 72 hours.
**First:** Extend is in `main` with all tests green, and its image is in our image store (step 3). Its certificate, sign-in table and settings were made with the others in steps 2 and 4.

1. **Data:** ask its old database whether anybody wrote since step 7 (`move/copy-postgres.sh still`). If somebody did, copy it once more into a new, empty database.
2. `deploys/by_hand.py release extend`: `migrate` runs, the app stays off. The new database must hold as many paired devices as the old one.
3. **Unused pairings** ran on while it was off, and many would end within seconds of the start. So one line gives all of them the time of the pause back (co-CTO, 26 December): `deploy/pods/after-the-pause.sql` in Extend's repo, once, after `migrate` and before the start. Count them before and after. Then ask the load balancer directly for **both** names, `backend.` and `api.`: each must say 503 with the right certificate, never 404. Now `start extend`, with one copy, and both names must say 200.
4. The co-CTO sends the list with **Extend's two addresses.** A device that was paired before must come back online by itself, within about a minute and a half once it knows the new address.
5. Put its new website online and sign in once. Then its page opens for visitors.
6. If more than 72 hours have passed: Accounts sends its failed reports to Extend once more.

**Good when:** an old pairing works again, and a new one too.
**If it fails before point 4:** `deploys/by_hand.py pause extend` and repair. The devices keep waiting, and nothing is lost.
**After point 4 we only repair.** The old server never starts again on its old data: it wouldn't know new pairings, and those devices would lose them.

## If something goes wrong
- **An app must stop at once:** `kubectl -n <app> scale deployment --all --replicas=0`. Then `deploys/by_hand.py pause <app>`, so that it stays off.
- **The pause gets too long:** after 24 hours Razorpay switches off its webhook, and Silicons must read their conversations in DM again. **So if the core isn't open after 12 hours, we decide: go on, or start the old apps.** Once it is open, only going on is left.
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
