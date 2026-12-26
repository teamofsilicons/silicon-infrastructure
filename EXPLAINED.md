# The new setup, explained

Last updated: 2026-12-26

## The words

- **Pod:** one running copy of one program, for example Hook's backend, in its own small box. It keeps nothing for itself. If it stops, nobody loses
  anything, and a new one starts within seconds.
- **Node:** one server that we rent from AWS. Many pods share it, like flats in a house.
- **Cluster:** all nodes together, plus the manager that decides which pod runs on which node. That manager is Kubernetes. AWS runs it for us; the
  service is called EKS.
- **Load balancer:** the front door. Every request to `backend.<app>.teamofsilicons.com` arrives there and goes to a pod that is ready.

We have two separate clusters: **staging**, where every change is tried first, and **production**, which people use.

## What decides that more pods start?

One number: how busy the pods of an app are.

1. Every app has at least two pods, on two different servers. If one server breaks, the other pod carries on.
2. Kubernetes looks at the pods several times a minute. When they use more than 70% of the processor share planned for them, it starts more.
3. When it gets quiet, it stops them again after about five minutes. Every app has an upper limit, so a mistake can't start hundreds.
4. When the servers are full, AWS adds a server by itself, and removes it when it is no longer needed. This has an upper limit too, so the bill can't run away.

So nobody has to press anything when many people come at once.

## What happens when somebody changes the code?

1. The change is merged to `main` on GitHub.
2. GitHub builds the program once and puts it on staging.
3. It is tested there. If a test fails, it stops, and production never sees it.
4. The same program goes to production. New pods start next to the old ones. An old pod stops only when a new one works.
5. If the new pods don't work, the old ones simply keep running, and the change is taken back by itself.

People notice nothing: no downtime.

## Where is the central file?

There is one folder on GitHub that describes everything that runs: this repository, `silicon-infrastructure`.

| You want to know or change | Look here |
|---|---|
| What an app needs: size, fewest and most pods | `deploy/pod.yaml` in the app's own repo |
| Its settings in staging or production | `apps/<app>/staging/settings.yaml` or `apps/<app>/production/settings.yaml` |
| Which version runs right now | `apps/<app>/production/release.yaml` |
| The servers, the databases, the network | `terraform/` |

A program called **Argo CD** reads this folder all the time and makes the cluster look exactly like it. So to change something, we change the file, and
to go back, we put the old file back. Nobody changes a server by hand any more.

## Where is the data?

Not in the pods. Records are in one Postgres database server, with a separate database for each app. Files are in S3, AWS's file storage. Passwords and
keys are in AWS Secrets Manager. Deleting every pod would lose nothing.
