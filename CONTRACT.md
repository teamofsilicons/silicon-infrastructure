# Shared names and rules inside this repository

Last updated: 2026-12-26

The chart, the Terraform and the deploy workflow are made separately. They fit together only if all three keep to this page.

## Folders

| Folder | What is in it |
|---|---|
| `chart/backend/` | The one Helm chart for every backend |
| `apps/<app>/needs.yaml` | What an app may have on AWS: buckets, AWS rights, database users, secret names, images, address. A person approves every change. The only app file that Terraform reads |
| `apps/<app>/<env>/pod.yaml` | Copy of the project's `deploy/pod.yaml`, taken at the deployed commit |
| `apps/<app>/<env>/settings.yaml` | Written by people: `env:` values, and overrides of size and scale |
| `apps/<app>/<env>/release.yaml` | Written by the deploy workflow only: `image` (repository and digest) and `commit` |
| `apps/<app>/<env>/values.yaml` | Made by `scripts/pod_values.py`. Never edited by hand |
| `argocd/<env>/` | What Argo CD reads |
| `platform/` | Shared parts in the cluster: secrets operator, metrics, load balancer classes, network rules |
| `terraform/production/1-base` | Network, image store, buckets, roles, GitHub sign-in, certificates. Costs nothing or cents when idle |
| `terraform/production/2-cluster` | Everything with a monthly price: cluster, servers, database, load balancer settings, alarms |
| `terraform/production/3-names` | Private names inside our network, once the load balancers exist |
| `.github/workflows/` | `deploy.yml` and `check.yml`, which every app repo calls; `record-release.yml`; this repository's own checks |
| `deploys/` | Scripts of the deploy workflow |
| `move/` | Copying and comparing databases |
| `sample-app/` | The small program used for the tests |
| `tests/` | Tests that need no AWS account |

## Names

- `<env>` is `production`, the only one we have. Nothing is called `staging` now, but every name has room for it.
- `practice` is not an environment. It is production's own setup, used with copies of the data before anybody uses it: other secrets, other buckets, other databases (`<app>_practice`), and no way out.
- `<app>` is `name` in pod.yaml: lower case letters, digits and `-`, at most 30 characters.
- Kubernetes namespace: `<app>`. ServiceAccount, Deployment and Service: `<app>`. A worker: `<app>-<worker>`. A job: `<app>-<job>`.
- Labels: `app.kubernetes.io/name: <app>`, `app.kubernetes.io/component: server | <worker> | migrate | <job>`, `silicon/group: core | app`.
- Secrets: AWS Parameter Store, encrypted, one for each name: `/silicon/<env>/<app>/<NAME>`, `/silicon/practice/<app>/<NAME>`. Terraform never sees a value.
- ECR repository: `silicon/<app>`, tags cannot change, tag = full commit, the last ten are kept. Deployed by digest, never by tag.
- A worker with its own `dockerfile`: ECR repository `silicon/<app>-<worker>`. `release.yaml` then also has `images: { <worker>: { repository, digest } }`, built and released together with the server's image.
- A worker with `reachable: true`: Service `<app>-<worker>`, port 8080, open only to pods of the same namespace.
- S3 bucket: `<prefix>-<env>-<app>-<name>`; `<prefix>` is a setting. Files that are already in S3 stay where they are: a setting outside this repository names the existing bucket, and Terraform then only gives the app access to it.
- IAM role of an app: `silicon-<env>-<app>`, given through EKS Pod Identity to namespace `<app>`, ServiceAccount `<app>`.
- IAM role for building: `silicon-build-<app>` (GitHub, branch `main` of that app's repo only; the GitHub subject is a setting per app, because new repos have numbers in it). It may push to and describe its own ECR repositories, and read the one secret `/silicon/github/release-app` (JSON: `app_id`, `installation_id`, `private_key`).
- IAM role `silicon-record-release`: only this repository, branch `main`, only `ecr:DescribeImages` on `silicon/*`.
- Two GitHub Apps. The release App may only start workflows in this repository. The cluster App reads this repository for Argo CD and writes commit statuses (`silicon/production`) on the app repos.
- Database: name and owner `<app>` with `-` as `_`. Extra users from `needs.postgres_users`: a short name becomes `<app>_<user>`; a name with `_` in it is used exactly as written, because Hook's and Briefcase's SQL names its users. No two apps may have the same.
- Address: `host` in pod.yaml, `backend.<app>.teamofsilicons.com`.
- ClusterSecretStore: `aws`. IngressClass `alb` (public, group `silicon`) and `alb-internal` (group `silicon-internal`). All backends share them.
- Calls between our own backends use the same address, `https://backend.<app>.teamofsilicons.com`. During the practice, private DNS inside our network answers with an internal load balancer,
  so practice copies reach only each other. Later it is the public one; the traffic stays inside AWS's network either way. HTTPS, names and settings never change. Setting: `SILICON_<APP>_BACKEND_URL`; the script refuses `ACCOUNTS_BACKEND_URL` and `ACCOUNTS_URL`. The token issuer stays `https://accounts.teamofsilicons.com`.

## Rules

- **An app can't give itself rights.** `pod_values.py needs --app <app> --from POD_YAML` writes needs.yaml. Rendering and recording a release stop when pod.yaml asks for
  something that needs.yaml doesn't allow. Then a person changes needs.yaml, runs Terraform, and starts the release again.
- The migrate job is an Argo CD `Sync` hook (wave -2, `BeforeHookCreation`), never `PreSync`. It stops after 900 seconds at most, a rollout counts as failed after 300 seconds.
- The build folder of every Dockerfile is the root of the app's repo.
- Port 8080, `/healthz`, `/readyz`. User and group 65532, not root, read-only disk, all capabilities dropped, `RuntimeDefault` seccomp, no ServiceAccount token.
- Network rules: pods of one namespace may reach each other on every port (Stream passes frames between its copies). From outside only the load balancer reaches the server. A worker with `internet: false` has no way out except to answer.
- A program believes `X-Forwarded-For` only from the networks in `TRUSTED_PROXY_NETWORKS`, and takes the last address in it that is not one of them. The chart sets it for every app to the load balancers'
  own subnets. Nothing else runs in them, and only they reach port 8080.
- **Practice copies** have no way out except to other practice copies, their database and their buckets. Workers and timed jobs don't run. Senders (Ting, push, email, payments, providers) get stand-ins.
- No connection pool between a program and Postgres (no RDS Proxy, no PgBouncer): apps use `LISTEN` and locks that belong to a connection.
- After an update, the Job `watch-<release>` looks for 15 minutes. The old version comes back when the new pods restarted twice, `/readyz` failed for 90 seconds, or in 5 minutes at least 10 answers and more than
  5 % were errors and that is more than 3 times the share of the hour before.
- Order of an update inside the cluster: settings and secrets, then the `migrate` job, then the new copies. A failed migrate stops the update, and the old copies keep running.
- Stopping: wait 10 seconds (the load balancer stops sending), then SIGTERM, then `stop_seconds` (30, at most 660) to finish.
- Argo CD sync waves: `-3` ServiceAccount, settings, secrets, network rules; `-2` migrate job; `0` server and workers; `1` the rest; last the watch job.
- The format of pod.yaml: `POD-STANDARD.md` plus `pod-yaml-additions.md`. The script refuses unknown keys, so a typing mistake is found.
- Nothing private in this repository: no account numbers, server addresses, names of live resources or secrets. Placeholders look like `000000000000` or `example`.
