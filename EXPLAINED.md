# The new setup, explained

Last updated: 2026-12-26

## The words

- **Pod:** one running copy of one program, for example Hook's backend, in its own small box. It keeps nothing for itself. If it stops, nobody loses
  anything, and a new one starts within seconds.
- **Node:** one server that we rent from AWS. Many pods share it, like flats in a house.
- **Cluster:** all nodes together, plus the manager that decides which pod runs on which node. That manager is Kubernetes. AWS runs it for us; the
  service is called EKS. We have one cluster, in Mumbai, for production.
- **Load balancer:** the front door. Every request to `backend.<app>.teamofsilicons.com` arrives there and goes to a pod that is ready.

## How many pods run?

- **One pod per app is normal.** Accounts, Organizations and Ting always have two, on two servers in two different buildings, because all others need them.
- **More start by themselves.** Kubernetes looks at the pods several times a minute. When they work hard, it starts more, and when it gets quiet, it
  stops them again after about five minutes. Every app has an upper limit, so a mistake can't start hundreds.
- **When the servers are full,** AWS adds one by itself and removes it later. This has an upper limit too, so the bill can't run away.

## What happens when something breaks?

- **A pod crashes:** it starts again within seconds.
- **A server dies:** Kubernetes needs almost a minute to be sure, waits 30 seconds, and starts its pods on another server. AWS brings a new server by itself.
  Apps with two pods carry on meanwhile. Apps with one pod are away for one to two minutes.
- **AWS replaces a server** (it does this regularly, for security updates): an app with one pod is away for some seconds.

If an app must never be away, give it two pods. That is one number in its file.

## What happens when somebody changes the code?

1. The change is merged to `main` on GitHub. That is only possible when its checks passed.
2. GitHub builds the program once and runs all backend tests with exactly this build. If one fails, nothing goes live.
3. The database gets what the new version needs. Things are only added, so the old version still works.
4. New pods start next to the old ones. An old pod stops only when a new one works. If the new ones aren't ready within five minutes, the old ones stay.
5. For 15 minutes the new version is watched. If it crashes twice, stops answering, or gives clearly more errors than before, the old version comes back by itself,
   and GitHub shows a red mark on the change.

People notice nothing, and nobody has to press a button. The last ten versions are kept, and one command brings any of them back.

## Where is the central file?

One folder on GitHub describes everything that runs: this repository, `silicon-infrastructure`.

| You want to know or change | Look here |
|---|---|
| What an app needs: size, fewest and most pods | `deploy/pod.yaml` in the app's own repo |
| Its settings | `apps/<app>/production/settings.yaml` |
| Which version runs right now | `apps/<app>/production/release.yaml` |
| The servers, the databases, the network | `terraform/` |

A program called **Argo CD** reads this folder all the time and makes the cluster look exactly like it. So to change something, we change the file, and
to go back, we put the old file back. Nobody changes a server by hand any more.

## Where is the data?

Not in the pods. Records are in one Postgres database server, with a separate database for each app. Files are in S3, AWS's file storage. Passwords and
keys are stored encrypted at AWS. Deleting every pod would lose nothing.
