# The final deployment, step by step

Last updated: 2026-12-26, 15:45 IST. For the CTO and the co-CTO. **Nothing here has been started.**
More about the data: [MOVE-PLAN.md](MOVE-PLAN.md). Names of servers and exact commands are in the private notes, because this repo is public.

**In one sentence:** we prepare everything while people keep working, then all 22 apps pause together, their data is copied and compared, and they start again in Mumbai.

**How long the apps are off: about 4 hours.** Payments, DM, Commit and Remind come back about half an hour later. This is an estimate; step 5 gives us a measured time. I suggest telling people "up to 6 hours".

**Going back:** until step 11 we can stop at any moment and start the old apps again. Nobody loses anything they saved.
**From step 11 on, people save new things in Mumbai, so from then on we repair and don't go back.** Nobody has tested a copy back to the old servers.

## All steps at a glance

| Step | What | Who | Time (estimate) | Apps off? | Can we go back? |
|---|---|---|---|---|---|
| 1 | Do what can't wait | AWS manager, co-CTO | 1 hour | no | yes |
| 2 | Finish AWS in Mumbai | AWS manager | 1 hour | no | yes |
| 3 | GitHub builds all images | co-CTO, app managers | 2 hours | no | yes |
| 4 | Start the servers, store the settings and keys | AWS manager | 1 hour | no | yes |
| 5 | Rehearsal | AWS manager, infrastructure manager | 2 to 3 hours | no | yes |
| 6 | **Stop** all old apps | AWS manager | 30 min | **yes** | yes |
| 7 | Copy and compare | AWS manager | 30 min | **yes** | yes |
| 8 | Put the data in place | infrastructure manager, AWS manager | 45 min | **yes** | yes |
| 9 | Change what must be different in the copy | Accounts and Waveform managers | 15 min | **yes** | yes |
| 10 | Start 18 apps and try each one | all managers | 90 min | **yes** | yes |
| 11 | **Switch** the addresses | co-CTO, Websites manager | 30 min | **yes**, until this is done | only in the first minutes |
| 12 | Start the last 4 apps | their managers | 30 min | only these 4 | no |
| 13 | Watch | all | 1 hour | no | one app at a time |

**Where the times come from.** Measured today: the backup of everything took 20 minutes, and GitHub needed 7 to 34 minutes to test and build one app.
In a test cluster a new app was live after about 2 minutes. The rest is estimated.

## What the CTO decides first
1. **When does the pause start?** I recommend a morning, so that a whole day is left if something goes wrong.
2. **One or two copies of each app?** I recommend one for the start, and two soon after for the apps that can. With one copy, an app can be away for up to two minutes when a server dies.
   Two of every app need larger servers, about $28 more a month (estimate).
3. **Vercel:** the paid plan for $20 a month, or wait with five websites until 27 December, about 05:30 IST? Without the new Accounts website nobody can sign in.
4. **Linux packages in Apps:** may we connect their checker, which stays in the old region, to Mumbai? Until then nobody can upload one. Everything else in Apps works.
5. **The yes for step 11,** when they have seen the results of step 10.

## What is still missing before the pause can start
| What | Who |
|---|---|
| Extend is not pod ready | Extend's manager |
| Apps' new version, which also contains the program that moves its data, is still being tested | Apps' manager |
| 19 of 22 certificates still need their record at Namecheap (step 1) | co-CTO |
| The program that copies today's settings and keys inside AWS, and the list for stopping | AWS manager |
| 13 tables for the sign-ins on the websites. Without them, the new websites of 12 apps refuse every sign-in | infrastructure manager |
| Vercel: 13 new projects (ten websites, three documentation sites), and the switch in step 3. Both need a yes first | co-CTO, then Websites manager |
| The test of all apps together, with their final versions | system test |

## Before the pause: nobody notices anything

### Step 1. Do what can't wait
- **Stream:** copy its file with the rooms (`rooms.json`) into the private backup, **before anybody does anything else on that server.** Stream has no regular backup. We have a copy from 26 December, 07:22 IST, but the file has changed since.
- **Ring:** copy the files of its calls once more **before 27 December, 05:30 IST.** After that the old storage archives them.
- **Browser:** copy its new recordings from the evening of 27 December on, once a day. The old storage deletes them after two days.
- **Namecheap:** add the certificate records **before 29 December, 07:44 IST.** Add the second address of Extend too, as soon as AWS names its record.
- **The day before the pause:** set the waiting time (TTL) to 60 seconds for every address that we change in step 11.
- Somebody clicks on the link in AWS's mail about alarms. Without that no alarm arrives.

**Good when:** the copies have the same size and checksum, and AWS shows all certificates as issued.
**If it fails:** nothing is lost, because we only read and add. If Ring's date is missed, AWS needs up to 12 hours to bring a file back.

### Step 2. Finish AWS in Mumbai
- Apply the newest Terraform, with this computer's address and GitHub's right to upload images. It may only add things, apart from who may reach the cluster and which websites may use the file buckets.
- Make the two functions, for Briefcase's previews and Browser's videos (`terraform/production/5-functions`). Then put their addresses into `1-base`.
- Make the sign-in tables for the websites. The websites are built with their names, so they must exist before step 3.

**Good when:** a second plan shows no changes.
**If it fails:** nobody uses it yet. We repair it, or take it away again.

### Step 3. GitHub builds all images. Nothing goes live
1. An admin of our GitHub organization checks that `SILICON_DEPLOYS` isn't set anywhere yet. We protect `main` of this repo, and people from outside need our yes before their tests run.
2. **Vercel:** a merge must not put a new website live by itself. Six websites do that today: Accounts, Developers, Browser, Starter, Ting and Connect. We switch it off for them, so that they are built now and shown only in step 11.
   - **Accounts and Ting wait.** Their old servers fetch the pages from Vercel, so the new pages could appear too early, and then nobody can sign in. First we test this with an empty project.
   - A website keeps the settings it was built with. So the sign-in tables, the keys and the address of Briefcase's new bucket must be in Vercel first.
   - Until step 11 nobody builds an old website again. The three documentation sites need no backend and can move now.
3. Each app manager checks that no old pipeline still sends `main` to an old server.
4. `SILICON_DEPLOYS` = `images`. Then merge `next/pods` into `main`, app by app. GitHub tests, builds and uploads.

**Good when:** every app has the image of its newest commit, and all old apps and websites still run.
**If it fails:** `SILICON_DEPLOYS` = `off`, and undo that app's merge. The other apps go on.

### Step 4. Start the servers, store the settings and keys
- `argocd/install/setup.sh` starts the servers and Argo CD, the program that puts new versions live.
- A program copies today's settings and keys inside AWS into the new store. Nobody sees a value. It makes the few new ones and compares the names.

**Good when:** four parts say "Healthy", and no name is missing. From now on we also pay for the servers.
**If it fails:** we remove them, and the costs stop.

### Step 5. Rehearsal
1. **Sample app:** start it, open it, then pause it. Paused, its address must answer 503, **never 404.** Extend's devices delete their pairing after a 404.
2. **Databases:** copy all of them while people work, and compare every row.
3. **Files:** copy those of Briefcase, Browser and Ring to their new buckets now. In the pause we then only copy what changed. Also measure how long Apps' files take (10 GB). They come from a server and not from a file storage, so they are the slowest.
4. **Inner addresses** (`terraform/production/3-names`): inside Mumbai the apps now find each other there. Everybody else still reaches the old servers.
5. **Practice copies** of Contacts, Accounts and Interfaces, without any real key and without Ting.
6. Clean up: delete the practice copies and their databases. Make the empty real ones with `move/new-databases.sh`.

**Good when:** every row is the same, and we have a measured time for the pause.
**If it fails:** there is no pause yet. We repair it and rehearse again.

## The pause: all apps are off

### Step 6. Stop all old apps
**The CTO says "go".** From now on nobody releases anything the old way, because that would start an old app again.

1. **Look first.** Payments: no payment or refund is running, and no bank transfer is under way. Connect: its program reads a fresh backup without an error.
2. **No new work:** Browser, Waveform and Ring take nothing new and finish what runs, at most 20 minutes.
3. **Backup timers,** because some of them start their app again.
4. **Remind, Commit, Payments and DM.** Remind's sender must stop before Ting, Accounts and Hook, or it gives up reminders.
5. **Extend, Stream, Starter, Briefcase, Calc, Connect, Present, Write, Apps, Interfaces,** then Browser, Waveform and Ring.
6. **Contacts, Organizations, Hook, Ting, and Accounts last.**

Every program is also switched off for a restart of its server. Apps, Browser, Connect and Ting make one last backup after the stop, and we move that one. Stream's file is copied again too.
**The old addresses may only say "away" (502 or 503) or nothing.** Never "OK": Razorpay would think its message arrived. Never "not found": installed programs would throw away their sign-in.

**Good when:** no program is connected to any old database, and every old address says "away".
**If it fails:** start the old programs again, in the order of step 10. About 20 minutes.

### Step 7. Copy and compare
- **Databases:** `move/all.sh` copies all of them from the same moment and compares every row. It refuses to start while anybody is still connected.
- **Files:** Briefcase, Browser and Ring, only what changed since step 5. Browser's recordings at the earliest 15 minutes after its stop.
- **Before step 8 changes anything:** Commit, Payments and Write do their own check on the copy.

**Good when:** "All databases are copied and proven", the buckets have the same number and size of files, and the three checks are good.
**If it fails:** one difference is enough, and we don't go on. Copy that database again into a new, empty one. If it happens twice, we start the old apps and look for the reason in peace.

### Step 8. Put the data in place
- `deploys/by_hand.py release <apps>` records all 22 apps, still off. The cluster brings each database to the new version.
- `move/send-files.sh <app>` brings the old files of Apps, Browser, Calc, Connect, Interfaces, Present, Ring, Starter, Stream, Ting and Write. Each app's own program compares every file and row.
- Briefcase reads every copied file and compares it with its database. Remind's script sets the rights of its database users.

**Good when:** it says "ITS DATA IS IN PLACE" for each of these 12 apps, and every new address answers 503.
**If it fails:** that app stays off, and its message says why. Repair it, then `deploys/by_hand.py again <app>`, and send the files again. The old side was only read.

### Step 9. Change what must be different in the copy
- **Accounts:** the addresses to which it reports to other apps, and the return addresses for sign-ins. We change them and never remove them, or waiting messages are lost.
- **Waveform:** recordings that wait for Briefcase are kept longer, by the length of the pause.

**Good when:** the Accounts manager's list is done, line by line.
**If it fails:** the old data still has the old addresses. Correct the line, or go back as in step 6.

### Step 10. Start 18 apps and try each one
`deploys/by_hand.py start <app>`, in this order:
**Accounts, Organizations, Contacts, Apps, Interfaces, Ting, Hook, Briefcase, Starter, Stream, Extend, Ring, Browser, Calc, Connect, Present, Waveform, Write.**

- Try each app directly at the new load balancer, with a test account: read something old, open something encrypted, save something new.
- **Payments, DM, Commit and Remind stay off,** because they charge or send by themselves.
- The websites can't be tried yet. They need the addresses of step 11.

**Good when:** `/readyz` is good, and each app's manager says yes.
**If it fails:** one app: `deploys/by_hand.py pause <app>`, repair, start again. Without Accounts nothing works: if it can't be repaired, we go back.
**All the way back:** pause all apps, wait until nothing runs in Mumbai, then start the old ones. What we saved as a test is gone. A few emails and messages may arrive twice.

## The switch

### Step 11. Switch the addresses
1. Ask every old database once more whether anybody wrote since the copy.
2. **The CTO says yes.**
3. Change 21 addresses at Namecheap, and Stream's own one.
4. Show the new websites: Accounts first, then the others in the order of the Websites manager. Point their addresses at Vercel. Afterwards new versions may go live by themselves again. If the websites are not built yet, this takes an hour longer.
5. When these work, change **Extend's two addresses last.** Once a device has talked to the new Extend, there is no way back for it.
6. Switch the inner addresses off. Then one real message from Accounts must reach another app.

**Good when:** every address answers from Mumbai, and a person can sign in on each website.
**If it fails:** in the first minutes, before anybody saved something, we go back: pause the new apps, old addresses, old websites, old apps. After that we repair the one app that has trouble.

### Step 12. Start the last four apps
1. **Payments:** somebody who was signed in before still gets in, and its log names no value that can't be opened. Otherwise stop it at once. Then compare every day of the pause with Razorpay, and look there: is the webhook on?
2. **DM and Remind:** register their types of messages at Ting first.
3. Start **DM**, then **Commit**, and **Remind** last.

**Good when:** one real message arrives, once.
**If it fails:** `deploys/by_hand.py pause` for the one that makes trouble. The others go on. **None of the four ever goes back to its old server** once it has charged or sent something, or the same thing happens twice.

### Step 13. Watch for an hour
Errors, sign-ins, waiting messages. Switch on the two alarms of the load balancer.

**Good when:** an hour passes without a new kind of error.
**If one app fails:** `deploys/by_hand.py back <app> <version>`, or repair it and `release` again.

## If something goes wrong
- **An app must stop at once:** `kubectl -n <app> scale deployment --all --replicas=0`. Then `deploys/by_hand.py pause <app>`, so that it stays off.
- **The pause gets too long:** after 24 hours Razorpay switches off its webhook, and Silicons must read their conversations in DM again. **So after 12 hours at the latest we decide: go on, or start the old apps.**
- **Never** run the old and the new server of an app at the same time.
- **Extend:** once a device has talked to the new server, the old one must never start on its old data, or that device loses its pairing.

## Afterwards
- **New versions** go out with `deploys/by_hand.py release <app>` at first. For "merge and it is live by itself", somebody makes two GitHub Apps and one key ([DEPLOYS.md](DEPLOYS.md), "Keys"). That takes about a quarter of an hour, and can wait.
- **Two copies** for the apps that can do it, if the CTO says yes.
- **The checker for Linux packages,** if the CTO says yes: `terraform/production/4-checker`, one way back and one firewall rule on the old side, then its address in `2-cluster`.
  Test it with the largest package (180 MB): it must be done within 100 seconds. Way back: `terraform destroy` in that folder.
- **The old servers stay untouched** for two weeks. Then the CTO sees the list with prices, and only their yes removes anything.
