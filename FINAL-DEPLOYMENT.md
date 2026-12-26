# The final deployment, step by step

Last updated: 2026-12-26. For the CTO and the co-CTO. **Nothing here has been started.** Details of the data: [MOVE-PLAN.md](MOVE-PLAN.md).

**In one sentence:** we prepare everything while people keep working, then all 22 apps pause together, their data is copied and compared, and they start again in Mumbai.

**The rule for going back:** until step 11 we can stop at any moment and start the old apps again, and nobody loses what they saved. **From step 11 on people save new things in Mumbai.
From then on we repair forward.** A copy back to the old servers is not tested.

## What the CTO decides first
1. **When the pause starts.** Step 5 tells us how long it takes. We have no number yet.
2. **One or two copies of each app.** One is enough to start; an update or a dead server then means up to two minutes away. We recommend one for the start, and two for the apps that can do it soon after the move. One of each fits on two servers with 4 GB. Two of every app need servers with 8 GB, about $28 more a month (estimated).
3. **Yes to step 11,** after seeing the results of step 10.

## Before the pause: nobody notices anything
| | What we do | Who | Good when | The way back |
|---|---|---|---|---|
| 1 | Add the certificate records at Namecheap, **before 29 December, 07:44 IST**. A day before the pause: waiting time (TTL) of all `backend.` records to 60 seconds | co-CTO | AWS shows 22 certificates as issued | Delete the records. Nothing uses them yet |
| 2 | AWS: the newest plan with this computer's address and GitHub's right to upload images. It may only add things, apart from who may reach the cluster and which websites may use the file buckets. Also the two functions in Mumbai, Briefcase's for previews and Browser's for smaller videos: `terraform/production/5-functions`, then their addresses into `1-base` | AWS manager | The plan afterwards is empty | Take the right away again |
| 3 | On GitHub: `SILICON_DEPLOYS` = `images`. Then merge each app's `next/pods` into `main`. GitHub builds, tests and uploads the images. **Nothing goes live.** First check for each repo that no old pipeline still sends `main` to an old server or website | co-CTO, app managers | Every app has its image for the newest commit | `SILICON_DEPLOYS` = `off`, undo the merge |
| 4 | Start the servers and Argo CD: `argocd/install/setup.sh`. A program copies today's settings and keys inside AWS into the new store, makes the few new ones, and compares the names | AWS manager | Four parts say "Healthy", no name is missing | Remove them. Costs stop with them |
| 5 | **Rehearsal:** copy all databases once while people work, and compare. Start our small sample app, because the inner load balancer only exists after the first app. **Then** switch on the **inner addresses** (`terraform/production/3-names`): inside Mumbai the apps find each other there, while everybody else still reaches the old servers. **Only then** start Contacts, Accounts and Interfaces as practice copies, without any real key and without Ting | AWS manager | Every row is the same. Now we know how long the pause is. Before step 6 the practice copies and practice databases are deleted, and the empty real ones are made: `move/new-databases.sh` | Delete the databases and the inner addresses |

## The pause
| | What we do | Who | Good when | The way back |
|---|---|---|---|---|
| 6 | The CTO says "go". Stop all old programs, workers and timers, in the order of the stop notes | AWS manager | No program is connected to any old database | Start the old programs, one command each |
| 7 | Copy and compare all databases at once: `move/all.sh`. Copy the files of Briefcase, Browser and Ring to their new buckets | AWS manager | "All databases are copied and proven", same number and size of files | As in 6. The old side was only read |
| 8 | Record all apps, still switched off: `deploys/by_hand.py release <apps>`. The cluster runs `migrate`. Then the old files of Apps, Browser, Calc, Connect, Interfaces, Present, Ring, Starter, Stream, Ting and Write: `move/send-files.sh <app>`. For Briefcase the same step reads every copied file and compares it with the database | infrastructure manager, AWS manager | "ITS DATA IS IN PLACE" for each | As in 6 |
| 9 | In the copied data of Accounts: change the addresses to which it reports to other apps, and the return addresses for sign-ins | Accounts manager | Its list is done, line by line | As in 6. The old data still has the old addresses |
| 10 | Start with `deploys/by_hand.py start <app>`, one after the other: **Accounts, Organizations, Contacts, Apps, Interfaces, Ting, Hook, Briefcase, Starter, Stream, Extend, Ring, Browser, Calc, Connect, Present, Waveform, Write.** Try each one directly at the new load balancer, with a test account: read something old, save something new. **Payments, DM, Commit and Remind stay off,** because they charge or send by themselves | all | `/readyz` is good and each app's manager says yes | `deploys/by_hand.py pause <apps>`, wait until nothing runs, then start the old programs. A few emails and messages that were waiting may then arrive twice |

## The switch
| | What we do | Who | Good when | The way back |
|---|---|---|---|---|
| 11 | Ask every old database once more whether anybody wrote. **The CTO says yes.** Change the 22 addresses at Namecheap, and Stream's own one. Put the websites with the new addresses online. Briefcase's and DM's also need the address of Briefcase's new bucket, or large files don't work there. Then switch the inner addresses off | co-CTO, Websites manager | Every address answers from Mumbai | Only in the first minutes, before anybody saved something: the old addresses again |
| 12 | Start Payments, DM, Commit, and Remind last. Look at Razorpay: is its webhook on? | their managers | One real message arrives, once | `pause` the one that makes trouble. The others go on |
| 13 | Watch for an hour: errors, sign-ins, waiting messages. Switch on the two alarms of the load balancer | all | An hour without a new error | One app: `deploys/by_hand.py back <app> <version>`, or repair and `release` again |

## Afterwards
- **New versions** go out with `deploys/by_hand.py release <app>` at first. For "merge and it is live by itself", somebody makes two GitHub Apps and one key ([DEPLOYS.md](DEPLOYS.md), "Keys"). That takes a person about a quarter of an hour, and can wait.
- **Two copies** for the apps that can do it.
- **Linux packages for Apps:** the package checker stays on its server in the old region for the start. Before anybody can upload one, the CTO says yes to a private connection between
  the two networks: `terraform/production/4-checker`, one way back and one firewall rule on the old side, then the checker's address in `2-cluster`. Test it with the largest package
  (180 MB): it must be done within 100 seconds. Way back: `terraform destroy` in that folder. Everything else in Apps works without it.
- **The old servers stay untouched** for two weeks as a proof of the old state. Then the CTO sees the list with prices, and only their yes removes anything.

## If something goes wrong
- **An app must stop at once:** `kubectl -n <app> scale deployment --all --replicas=0`. Then `deploys/by_hand.py pause <app>`, so that it stays off.
- **The comparison finds one difference:** we don't switch. The old apps start again, and we look for the reason in peace.
- **The pause gets too long:** the old apps must be back within 24 hours, or Razorpay switches off its webhook. So we decide after 12 hours at the latest.
- **Extend is special:** once a device has talked to the new server, the old one must never start on its old data, or that device loses its pairing.
