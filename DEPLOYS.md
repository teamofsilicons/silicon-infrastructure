# How a backend goes live

You merge to `main` in the app's repo. Everything after that happens by itself: build, test, release, 15 minutes of watching, and on trouble the way back
to the last good version. You only look when the run in the **Actions** tab is red.

Some words: an **image** is the packed program. The **cluster** is the group of servers that runs all backends. A **copy** is one running program; most
backends have one. **Argo CD** is a program inside the cluster. It reads this repo every minute and makes the cluster look like the files here.
Nobody outside can give the cluster orders, not even GitHub: it only reads.

## From merge to production

| | What happens | What stops it |
|---|---|---|
| 1 | You merge. `backend.yml` in the app's repo calls `deploy.yml` of this repo | Another commit than one on `main`: nothing starts |
| 2 | `deploy/pod.yaml` is checked, and every image is built once, for ARM | A mistake in the file, or a build that fails |
| 3 | `deploy/pods/test.sh` runs **all** backend tests, with exactly this image | One failing test, or no such file. Nothing has been uploaded yet |
| 4 | Is the variable `SILICON_DEPLOYS` set to `on`? | If not, the run ends here, green, and says "deploys are switched off". With `images` it also does step 5 and ends then |
| 5 | The run signs in to AWS, for minutes and without a stored password, and uploads the images. Their tag is the commit | AWS accepts only `main` of this one repo, and the role can upload only this app's images |
| 6 | It asks this repo to record the release (`record-release.yml`). That run checks everything again and writes `apps/<app>/production/` | The commit isn't on `main` or is older than what runs; an image is missing or belongs to another commit; pod.yaml wants more than `needs.yaml` allows |
| 7 | Argo CD sees the new files within about a minute and runs `migrate`, the change to the database | `migrate` fails: nothing else changes, the old copies stay |
| 8 | New copies start next to the old ones. An old copy goes only when a new one is ready. With `update: stop_first` the old copy stops first, and the app is away for about 30 seconds | Not ready, and no progress for 5 minutes: the old version stays, or is started again |
| 9 | A small job watches the new version for 15 minutes | See "What counts as trouble" |
| 10 | Argo CD writes a green or red mark `silicon/production` on your commit. The run was waiting for it | Red, or no answer within an hour: the job "Put the last good release back" starts |

Green means: exactly this commit's images run, all copies are ready, and they were watched for 15 minutes. A mark that arrives late, from an earlier release,
doesn't count: each mark carries the time of its release.

### What counts as trouble

While it watches, the first of these ends the release:

- the new copies restarted twice or more, all together, workers included
- `/readyz` failed six times in a row (90 seconds)
- in 5 minutes at least 10 answers were errors (5xx), and more than 5 % of all, and more than 3 times the share in the hour before
- called through the load balancer, `/readyz` doesn't answer 200, or the address in `signed_in_path` (pod.yaml) doesn't answer 401 without a sign-in, six times in a row.
  If that address lets somebody in without a sign-in, once is enough. After the first right answers it isn't asked again

The numbers of errors come from the load balancer through CloudWatch. If something can't be asked, the job says so and the other signs still count.

### Going back by itself

The last good release is recorded again, with all its images. Argo CD treats it like any release, only `migrate` doesn't run. The version
that was there just before has been watched already, so it is green as soon as its copies are ready. If going back fails as well, nothing more happens by itself. A person has to look.

## What a project adds

1. `Dockerfile` and `deploy/pod.yaml` (format: `scripts/README.md`)
2. `deploy/pods/test.sh IMAGE`: the one command that runs all backend tests with this image and ends with an error if one fails. The image of a worker
   with a Dockerfile of its own comes as a variable with the worker's name, for example `CONVERTER_IMAGE`
3. `.github/workflows/backend.yml`, exactly this file (it is `deploys/backend.example.yml`):

```yaml
name: Backend

on:
  pull_request:
  push:
    branches: [main]

permissions: {}

# Pull requests: only the newest commit is checked. main: one release at a time, and of the waiting ones only the newest stays.
concurrency:
  group: backend-${{ github.event_name == 'pull_request' && github.ref || 'main' }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  check:
    if: github.event_name == 'pull_request'
    permissions:
      contents: read
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/check.yml@main

  deploy:
    if: github.event_name == 'push'
    permissions:
      contents: read
      id-token: write
      statuses: read
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/deploy.yml@main
    secrets:
      aws_account: ${{ secrets.SILICON_AWS_ACCOUNT }}
```

In this repo, once per app: a line in `deploys/known-apps.json`, and `needs.yaml` and `settings.yaml` in `apps/<app>/`.

## Going back by hand

```
deploys/back.sh hook             the last good version
deploys/back.sh hook 1a2b3c4     exactly this version
```

Or in the browser: this repo, **Actions**, **Record a release**, **Run workflow**. The newest 20 versions of each app are kept.
Then undo the change in the app's repo too. Otherwise the next merge brings it back.

**If GitHub is down**, stop Argo CD, go back inside the cluster, and start it again when GitHub works:

```
kubectl -n argocd scale statefulset argocd-application-controller --replicas=0
kubectl -n hook rollout undo deployment/hook
kubectl -n argocd scale statefulset argocd-application-controller --replicas=1     # later. It then makes everything like the files here again
```

## Questions that come up

**The run died halfway.** Before step 6 nothing has changed. After it, the cluster finishes by itself, because it only needs the files here. When the waiting
job dies, the way back starts, because nobody saw a green mark. If you want the new version anyway, run the failed run again.

**Two merges, one after the other.** The second waits until the first is done. A third takes the place of the waiting second, and contains it anyway.
In a hurry? Cancel the running one: the last good version comes back, then the newest merge starts.

**The database was already changed, then the version went back.** The change stays; going back never touches the database. So an old version must work with the
newer database: a release may only add things. Remove a column only in a later release, when no version you might go back to uses it.

**pod.yaml needs a new right** (a bucket, a secret, an address). Recording stops and names what is missing. A person approves it in `apps/<app>/needs.yaml`, runs
Terraform, and starts the failed run again.

**Somebody changed something in the cluster by hand.** What our files say, Argo CD puts back within seconds. Something that was only added, such as one more
setting, it doesn't notice, and it stays. Change the files here instead.

**GitHub's limits.** The workflows use their own short-lived tokens, each with its own limit, so they don't share the limit of a person's account. When GitHub answers "too many
requests" while a run waits, it asks again later; that never brings an old version back.

## When it is stuck

| You see | Do this |
|---|---|
| Red in "All backend tests" | Fix the test in the app's repo. Nothing went live |
| Red in "Record the release" | Open this repo, **Actions**, the newest "release <app>" run. The last lines say why |
| Red in "Wait until...", the way back is green | The old version runs. The mark on the commit says what failed: `migrate`, not ready, crashed, or too many errors |
| The way back is red too | Look now: `kubectl -n <app> get pods`, then `kubectl -n <app> logs deployment/<app>`. Then `deploys/back.sh <app> <a version that worked>` |
| No mark after an hour | `kubectl -n argocd get applications`. Not "Synced"? `kubectl -n argocd describe application <app>`. No Argo CD at all? Run `argocd/install/setup.sh` again |
| You want to see Argo CD's website | It is off to save memory. The two commands are in `argocd/install/sizes.yaml` |

## Starting it all, once

You need `kubectl`, `helm`, `terraform`, `aws` and `python3`, and a sign-in to our AWS account.

1. **AWS:** steps 1 to 6 in [terraform/README.md](terraform/README.md). Without an accepted certificate everything works except the load balancer.
2. **Keys:** the two GitHub Apps and the deploy key, see "Keys" below. They can wait, but before that releases don't work and this repo must be public.
3. **Sign in to the cluster:** run the command that `terraform -chdir=terraform/production/2-cluster output -raw sign_in_to_the_cluster` prints.
4. **Start:** `argocd/install/setup.sh "$(kubectl config current-context)"`. It takes about five minutes and does this, in this order: which servers AWS may start; Argo CD with Terraform's
   settings; a test whether network rules really hold (without them a practice copy could reach real apps, so it stops if they don't); everything else, from Git. The last lines say what is still missing.
5. **Look:** `kubectl -n argocd get applications` shows `platform`, `external-secrets`, `metrics-server` and `cert-manager` as Synced and Healthy. `kubectl get clustersecretstore aws` says Ready.
6. **The first app:** put its secrets into Parameter Store, set `SILICON_DEPLOYS` to `on` only in its repo, and merge. `kubectl -n <app> get ingress` then shows the load balancer's address.
   Try the app there first: `curl --connect-to ::<that address>:443 https://<app's address>/readyz`. Only then change the DNS record at Namecheap.
7. **Alarms:** set `load_balancer_ready = true` in `2-cluster` and apply.

After a change of Terraform's settings (a switch, a new certificate, another network) run `setup.sh` again. That is how the cluster learns about it.
The shared parts are in `platform/` and `argocd/production/platform.yaml`, each program at a fixed version. A new version is a pull request that changes one line.

## Switching it on, and settings a person makes

`SILICON_DEPLOYS` is a variable, for one repo or for the whole organization. Only `on` means on. `off` stops new releases at once, also going back; what runs keeps running.

**This repo is public.** These settings make that safe:

1. **Rule for `main`** (Settings, Rules): only through a pull request with one approval, no force push, no deletion. On the bypass list: **deploy keys**, nothing else. As long as somebody
   releases with `deploys/by_hand.py`, that person must be on it too, because the script pushes to `main` directly. Allow only squash
   merging, because Argo CD compares the times of commits and a rebased commit keeps its old one. Don't make `check` a required check: it doesn't run for changes of texts only, and would then block them for ever.
2. **Actions, General**: approval for **all external contributors**; the workflow token may only read; actions must be pinned to a full commit.
3. **Who may start a workflow**: GitHub allows it to people and Apps with write access. So keep that list short. Even they get nothing from AWS on another branch than `main`.
4. No workflow here gives anything to a pull request: no secrets, no AWS, no `pull_request_target`.

**In every app repo** protect `main` in the same way: whoever can merge there can change production.

**Values**, best for the whole organization: variables `SILICON_AWS_REGION` and `SILICON_DEPLOYS`, secret `SILICON_AWS_ACCOUNT` (not really secret, but this hides it in public logs).
Don't add GitHub "environments" to these jobs: they change the name under which AWS knows the job, and the sign-in fails.

**Keys**, each stored in AWS Parameter Store as a SecureString, and nowhere else:

| Name | What it is | May only |
|---|---|---|
| `/silicon/github/release-app` | GitHub App, installed on this repo. Permission: Actions, read and write | start workflows here |
| `/silicon/github/cluster-app` | GitHub App, installed on this repo and all app repos. Permissions: Contents, read; Commit statuses, read and write | let Argo CD read this repo and write the marks |
| `/silicon/github/record-key` | Deploy key of this repo, with write access | push releases to `main` here |

The two Apps are stored as `{"app_id": "...", "installation_id": "...", "private_key": "..."}`, and need no webhook. The deploy key is the private half of `ssh-keygen -t ed25519`.

Why not deploy keys everywhere? A deploy key is simpler, but it can only read and push one repo. It can't start a workflow or write a mark on a commit. And why not one App for all? Every app's
build can read the release App's key. With that key, nobody can change a file here.

**The cluster**: run `argocd/install/setup.sh` again after changes in `argocd/install/`. We install Argo CD ourselves, because AWS's managed one stops every update after
[120 seconds, and that can't be changed](https://docs.aws.amazon.com/eks/latest/userguide/argocd-comparison.html). Ours needs up to an hour, because watching is part of the update.
