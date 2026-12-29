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
| `terraform/production/3-names` | Private names inside our network. Off; only for the practice before a move |
| `terraform/production/4-checker` | Private way to Apps' old package checker in another region. Not used any more, goes away soon |
| `terraform/production/5-functions` | The functions that Briefcase and Browser call. Off |
| `terraform/production/6-sign-ins` | Tables with the sign-ins of our websites at Vercel. Off |
| `terraform/production/7-helper` | A small server in the old region that reads the old databases, only for the days of the move. Off |
| `terraform/production/8-small-server` | One small server for older programs outside the cluster. It reaches the shared Postgres |
| `terraform/production/9-checker` | Apps' package checker, in a network of its own. Only Apps reaches it, on 4312 |
| `terraform/production/10-beetle` | Beetle's server, in the cluster's network, but without a way into it |
| `terraform/production/11-uploads` | Bucket and role for large files on their way from the website for developers to Apps |
| `terraform/production/12-small-files` | Bucket for the files of the older programs on the small server |
| `.github/workflows/` | `deploy.yml` and `check.yml`, which every app repo calls, and `release-website.yml` for those with a website; `record-release.yml`; this repository's own checks |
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
- ECR repository: `silicon/<app>`, tags cannot change, tag = full commit, the newest 20 are kept, whatever their age. Deployed by digest, never by tag.
- A worker with its own `dockerfile`: ECR repository `silicon/<app>-<worker>`. `release.yaml` then also has `images: { <worker>: { repository, digest } }`, built and released together with the server's image.
- A worker with `reachable: true`: Service `<app>-<worker>`, port 8080, open only to pods of the same namespace.
- S3 bucket: `<prefix>-<env>-<app>-<name>`; `<prefix>` is a setting. Files that are already in S3 stay where they are: a setting outside this repository names the existing bucket, and Terraform then only gives the app access to it.
- IAM role of an app: `silicon-<env>-<app>`, given through EKS Pod Identity to namespace `<app>`, ServiceAccount `<app>`.
- IAM role for building: `silicon-build-<app>` (GitHub, branch `main` of that app's repo only; the GitHub subject is a setting per app, because new repos have numbers in it). It may push to and describe its own ECR repositories, and read the one secret `/silicon/github/release-app` (JSON: `app_id`, `installation_id`, `private_key`).
- IAM role `silicon-record-release`: only this repository, branch `main`, only `ecr:DescribeImages` on `silicon/*` and the one secret `/silicon/github/record-key` (the private half of an SSH deploy key that may write to this repository).
- Two GitHub Apps. The release App (`/silicon/github/release-app`) may only start workflows in this repository. The cluster App (`/silicon/github/cluster-app`) reads this repository for Argo CD and writes commit statuses (`silicon/production`) on the app repos.
- Database: its name is `<app>` with `-` as `_`. Its owner is the user that runs `migrate`: `<app>_migrator` if `needs.postgres_users` names one, otherwise a user called `<app>`. All databases and users: `move/databases.txt`. Extra users from `needs.postgres_users`: a short name becomes `<app>_<user>`; a name with `_` in it is used exactly as written, because Hook's and Briefcase's SQL names its users. No two apps may have the same.
- Address: `host` in pod.yaml, `backend.<app>.teamofsilicons.com`.
- ClusterSecretStore: `aws`. IngressClass `alb` (public, group `silicon`) and `alb-internal` (group `silicon-internal`). All backends share them.
- Calls between our own backends use the same address, `https://backend.<app>.teamofsilicons.com`. Normally it leads to the public load balancer, inside our network too: several apps refuse to send webhooks to private
  addresses, and that protection stays. Only during the practice, private DNS answers with an internal load balancer, so practice copies reach only each other. The traffic stays inside AWS's network either way. HTTPS, names and settings never change. Setting: `SILICON_<APP>_BACKEND_URL`; the script refuses `ACCOUNTS_BACKEND_URL` and `ACCOUNTS_URL`. The token issuer stays `https://accounts.teamofsilicons.com`.

## Rules

- **An app can't give itself rights.** `pod_values.py needs --app <app> --from POD_YAML` writes needs.yaml. Rendering and recording a release stop when pod.yaml asks for
  something that needs.yaml doesn't allow. Then a person changes needs.yaml, runs Terraform, and starts the release again.
- The migrate job is an Argo CD `Sync` hook (wave -2, `BeforeHookCreation`), never `PreSync`. It stops after 900 seconds at most, a rollout counts as failed after 300 seconds.
- The build folder of every Dockerfile is the root of the app's repo.
- **One image, built once.** On `main` only `deploy.yml` builds. It runs `deploy/pods/test.sh IMAGE` with exactly this image, and uploads it only when all tests are good. A project uploads nothing itself. Workers with an
  image of their own get it as `<WORKER>_IMAGE`, for example `CONVERTER_IMAGE`.
- **The commit** arrives in every build as the argument `GIT_COMMIT_SHA`. An image that wants to say its version takes it with `ARG GIT_COMMIT_SHA=unknown`, as late as possible in the Dockerfile, because everything after it is built anew each time.
- **Addresses of our apps** stand in one file, `chart/backend/files/addresses.yaml`. Every pod gets the whole list: `SILICON_<APP>_BACKEND_URL` and `SILICON_<APP>_URL`. An app can't set these names itself; only a practice copy may put a
  harmless value in their place (`practice_stand_ins`).
- Port 8080, `/healthz`, `/readyz`, and `/health` with the same answer as `/healthz`: it is public, so it never answers counts, sizes or paths. User and group 65532, not root, read-only disk, all capabilities dropped, `RuntimeDefault` seccomp, no ServiceAccount token.
- Every pod gets `AWS_REGION` and `AWS_EC2_METADATA_DISABLED=true` from the chart. An app doesn't list them.
- The load balancer ends a silent connection after 900 seconds, the same as the longest `max_request_seconds`.
- **An app keeps quiet connections longer than the load balancer does (900 seconds), or closes them right after each answer.** Otherwise a call that comes in the moment of closing gets a 502. `axum::serve` never closes them by itself; hyper
  with a timer does it after 30 seconds and Node after 5, unless told otherwise.
- Optional: `also_hosts` in pod.yaml, at most 9 older names below our domain that lead to the same server (approved through needs.yaml, not in a practice copy), and `paused: true` in settings.yaml: only `migrate` runs, everything else stays at 0 copies until the line is gone.
- One copy of every program is normal. `update: stop_first` stops the old copy before the new one starts: then `max` is 1 and `stop_seconds` at most 30. Programs for live calls never use it.
- Network rules: pods of one namespace may reach each other on every port (Stream passes frames between its copies). From outside only the load balancer reaches the server. A worker with `internet: false` has no way out except to answer.
- A program believes `X-Forwarded-For` only from the networks in `TRUSTED_PROXY_NETWORKS`, and takes the last address in it that is not one of them. The chart sets it for every app to the load balancers'
  own subnets. Nothing else runs in them, and only they reach port 8080.
- **Practice copies** have no way out except to other practice copies, their database and their buckets. Workers and timed jobs don't run. They get no real secret except the address of their own database: every key,
  app secret and encryption key is made up in the right format.
- No connection pool between a program and Postgres (no RDS Proxy, no PgBouncer): apps use `LISTEN` and locks that belong to a connection.
- After an update, the Job `watch-<release>` looks for 15 minutes. The old version comes back when the new pods restarted twice, `/readyz` failed for 90 seconds, or in 5 minutes at least 10 answers and more than
  5 % were errors and that is more than 3 times the share of the hour before.
- Order of an update inside the cluster: settings and secrets, then the `migrate` job, then the new copies. A failed migrate stops the update, and the old copies keep running.
- Stopping: wait 10 seconds (the load balancer stops sending), then SIGTERM, then `stop_seconds` (30, at most 660; Ring's programs for live calls 18000) to finish.
- Largest request: 512 MB. Exceptions, because installed apps send such files in one piece today: Extend 1024, Briefcase 5120.
- Argo CD sync waves: `-3` ServiceAccount, settings, secrets, network rules; `-2` migrate job; `0` server and workers; `1` the rest; last the watch job.
- The format of pod.yaml: `POD-STANDARD.md` plus `pod-yaml-additions.md`. The script refuses unknown keys, so a typing mistake is found.
- Nothing private in this repository: no account numbers, server addresses, names of live resources or secrets. Placeholders look like `000000000000` or `example`.
