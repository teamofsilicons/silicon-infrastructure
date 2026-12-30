# How a backend goes live

You merge into `staging` in the app's repo. The candidate is tested and its image is stored in ECR. Nothing in the cluster changes.
When that branch is ready, merge it into `main`. GitHub promotes the tested image, records the release, publishes the website when the new copies are
ready, watches production for 15 minutes, and puts the backend and its website back together when needed. You only look when the run in the **Actions** tab is red.

Some words: an **image** is the packed program. The **cluster** is the group of servers that runs all backends. A **copy** is one running program; most
backends have one. **Argo CD** is a program inside the cluster. It reads this repo every minute and makes the cluster look like the files here.
Nobody outside can give the cluster orders, not even GitHub: it only reads.

## From merge to production

| | What happens | What stops it |
|---|---|---|
| 1 | A push to `staging` calls `deploy.yml` in candidate mode | A branch other than `staging` or `main`: nothing starts |
| 2 | `deploy/pod.yaml` is checked, every image is built for ARM, and `deploy/pods/test.sh` runs | A file, build, or test fails. Nothing has been uploaded |
| 3 | The run signs in to AWS and stores the tested images under the staging commit | AWS accepts only the app's `main` or `staging` ref, and the role can upload only this app's images |
| 4 | A merge commit from `staging` to `main` calls production mode. It copies the exact ECR manifests to the main commit tag without rebuilding or retesting code | Main was updated without a staging merge, or a tested image is missing |
| 5 | It asks this repo to record the release and Argo CD sees the new files within about a minute | The image is missing or belongs to another commit; `pod.yaml` wants more than `needs.yaml` allows |
| 6 | New copies start next to the old ones. An old copy goes only when a new one is ready | `migrate` fails, or a copy is not ready. The old version stays |
| 7 | All new copies are ready. Argo CD writes a yellow mark `silicon/production` on your commit, and a small job watches the new version for 15 minutes | See "What counts as trouble" |
| 8 | At the same time the website goes live, if this merge or an earlier one that failed changed it | Vercel can't build it, or its address answers 404 or an error: the website of before comes back, and the new backend stays |
| 9 | Argo CD writes a green or red mark on your commit | Red, or no answer within an hour: the last good release comes back, and the website of before with it |

Green means: exactly this commit's images run, all copies are ready, and they were watched for 15 minutes. A mark that arrives late, from an earlier release,
doesn't count: each mark carries the time of its release. The very first release of an app gets no yellow mark, so its website goes live after the 15 minutes.

### What counts as trouble

While it watches, the first of these ends the release:

- the new copies restarted twice or more, all together, workers included
- `/readyz` failed six times in a row (90 seconds)
- in 5 minutes at least 10 answers were errors (5xx), and more than 5 % of all, and more than 3 times the share in the hour before
- called through the load balancer, `/readyz` doesn't answer 200, or the address in `signed_in_path` (pod.yaml) doesn't answer 401 without a sign-in, six times in a row.
  If that address lets somebody in without a sign-in, once is enough. After the first right answers it isn't asked again

The numbers of errors come from the load balancer through CloudWatch. If something can't be asked, the job says so and the other signs still count.

### The website

Vercel builds one branch of the app's repo, `website`, and puts every build of it live. It doesn't look at `main`. The run moves that branch to your merge when something the website is
built from has changed, and back when the backend fails (`release-website.yml` and `deploys/website.py`; it reads in the same run how far the backend is). Nobody pushes to it by hand. In Vercel, the project's production branch is `website`, and new
builds get the domain by themselves (**Settings**, **Environments**, **Production**). A website without a backend, such as the one for developers, uses `main` there.

How the build went, the run reads from Vercel's deployment entry on GitHub, or from its mark on the commit when the project at Vercel writes no entries. A build that Vercel skips counts as failed, although its mark is green.

Pages and server never change at the same moment. New copies are ready first, then the pages follow about two minutes later. So a server must also work with the
pages of the release before.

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
    branches: [main, staging]

permissions: {}

# Pull requests: only the newest commit is checked. main: one release at a time, and of the waiting ones only the newest stays.
# staging has its own queue. In one queue with main, a push to staging would throw a waiting release away.
concurrency:
  group: backend-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  check:
    if: github.event_name == 'pull_request'
    permissions:
      contents: read
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/check.yml@main

  deploy:
    if: github.event_name == 'push' && (github.ref == 'refs/heads/staging' || github.ref == 'refs/heads/main')
    permissions:
      contents: read
      id-token: write
      statuses: write
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/deploy.yml@main
    secrets:
      aws_account: ${{ secrets.SILICON_AWS_ACCOUNT }}

  # Leave it out when the project has no website. It waits for `deploy` by itself, so it has no `needs`.
  website:
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    permissions:
      actions: read
      contents: write # moves the branch `website`, and nothing else
      deployments: read
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/release-website.yml@main
    with:
      paths: web docs # everything the build reads
      address: https://hook.teamofsilicons.com
```

Some projects still have the older file with a separate `website.yml`. It keeps working, but their website doesn't wait for the backend and doesn't come back with it.

The rights in it must be at least those that our jobs ask for. With fewer, GitHub refuses the whole run on `main` before it starts and writes no log. The check of a pull request
finds that (`deploys/check_callers.py`).

In this repo, once per app: a line in `deploys/known-apps.json`, and `needs.yaml` and `settings.yaml` in `apps/<app>/`.

## Packages

Some projects also make programs for people's computers, which come from Silicon Apps, and crates. They go out in the same release, after the backend:

| | What happens | What stops it |
|---|---|---|
| 1 | A push to `staging` compares the project with what is published | The code of the package has changed, but its version hasn't. A new version has no release notes |
| 2 | On `staging`, a new version is built for every system, each on its own kind of machine, and started there | A build or a start fails, or a system is missing. Then `main` doesn't take the commit |
| 3 | `staging` keeps these files for 90 days, with their SHA-256 | |
| 4 | On `main`, after the 15 minutes of watching, exactly these files are taken | The backend failed: nothing is published. A file is missing or is another one |
| 5 | Crates go to crates.io, then the release to GitHub if the project makes one there, then the packages to Silicon Apps as a test release | Silicon Apps can't start a package |
| 6 | The run installs the test release once, in an empty home, and starts it. Then everybody gets it | It doesn't install, or says another version |

So a new version is an ordinary change: raise the version in `Cargo.toml` and write `release-notes/VERSION.md`, what people should know about it. Without a new version nothing is
built and nothing is published. If publishing fails, the backend and the website stay. **Re-run failed jobs** goes on where it stopped: what is there already is left alone.

Publishing remembers its commit as the tag `packages-VERSION`. The comparison in step 1 needs that tag, so before the first automatic release it only warns.

**What a project adds.** `deploy/packages.toml`:

```toml
app = "hook"                                # its ID on Silicon Apps
crate = "silicon-hook-cli"                  # whose version the packages carry
targets = ["linux-x86_64", "macos-aarch64", "windows-x86_64"]   # one package for each, no more and no less
code = ["crates/cli", "crates/client"]      # a change here needs a new version. Paths as git takes them, also ":(exclude)crates/cli/tests"
crates = ["silicon-hook-client"]            # on crates.io, in the order in which they need each other
# notes = "release-notes/{version}.md"      # another place for the notes
# checked_in_build = true                   # the build starts each program itself, and writes no *.verification.json
# [github]                                  # also a release on GitHub, with SHA256SUMS
# tag = "v{version}"
# title = "Hook {version}"
# files = ["hook-*"]                        # which of the built files
# add = ["scripts/install.sh"]              # and which of the project's own
```

The workflow that builds the packages also starts with a push to `staging`, and asks first:

```yaml
name: Packages

on:
  push:
    branches: [staging]
  workflow_dispatch: # builds them to look at, whatever the version is

permissions:
  contents: read

concurrency:
  group: packages-${{ github.event_name == 'push' && github.ref || github.run_id }}
  cancel-in-progress: true

jobs:
  plan:
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/packages.yml@main
    with:
      step: plan
      by_hand: ${{ github.event_name != 'push' }}

  package:
    needs: plan
    if: needs.plan.outputs.build == 'true'
    strategy:
      matrix:
        include:
          - { target: linux-x86_64, os: ubuntu-24.04 }
          - { target: macos-aarch64, os: macos-15 }
          - { target: windows-x86_64, os: windows-2022 }
    runs-on: ${{ matrix.os }}
    timeout-minutes: 45
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - run: python scripts/package-cli.py --target ${{ matrix.target }} # a .tar.gz with apps.yaml, and NAME.verification.json
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: hook-${{ matrix.target }}
          path: dist/*

  keep:
    needs: [plan, package]
    uses: teamofsilicons/silicon-infrastructure/.github/workflows/packages.yml@main
    with:
      step: record
```

And one more job in `backend.yml`:

```yaml
packages:
  needs: deploy
  if: github.ref == 'refs/heads/main'
  permissions:
    actions: read # the files that staging kept
    contents: write # the release on GitHub, and the tag packages-VERSION
    id-token: write # the sign-in at crates.io and Silicon Accounts, instead of a stored key
  uses: teamofsilicons/silicon-infrastructure/.github/workflows/publish-packages.yml@main
```

**What a person does once per project.** No key is stored anywhere; three places must know this repo instead:

1. GitHub, **Settings**, **Environments**: an environment `release` that only the branch `main` may use.
2. Silicon Accounts, as the custodian of the Silicon that publishes, which must be an author of the app:
   `silicon-accounts silicon trust add si:tos --github teamofsilicons/REPO --claim ref=refs/heads/main --claim environment=release --name packages`
3. crates.io, for each crate, as its owner: **Settings**, **Trusted Publishing**, **Add**: this repo, workflow `backend.yml`, environment `release`. A crate that is new there gets its
   first version by hand.

Then set the variable `SILICON_PACKAGES` to `on`. Until then a run on `main` only says what it would have published. The first version of an app on Silicon Apps is also published by hand.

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
| Red in "Publish the website" | The old pages are live, with the new backend. Fix it and merge again: the next release makes up for it, even if it changes no page |
| The run on `main` is red after 0 seconds and has no log | GitHub refused to start it ("startup failure"). Compare `backend.yml` with the example above |
| Red in "Is there a new version?" | The lines say which version to raise, or which notes are missing |
| "The job was not acquired by Runner" while a package is built | GitHub had no free computer of that kind, most often a Mac. **Re-run failed jobs** builds only the missing ones |
| Red in "Publish the packages" | The new backend is live, and people still get the packages of before. Read the last lines, then **Re-run failed jobs** |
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
6. **The first app:** put its secrets into Parameter Store and merge a tested `staging` branch into `main`. `kubectl -n <app> get ingress` then shows the load balancer's address.
   Try the app there first: `curl --connect-to ::<that address>:443 https://<app's address>/readyz`. Only then change the DNS record at Namecheap.
7. **Alarms:** set `load_balancer_ready = true` in `2-cluster` and apply.

After a change of Terraform's settings (a switch, a new certificate, another network) run `setup.sh` again. That is how the cluster learns about it.
The shared parts are in `platform/` and `argocd/production/platform.yaml`, each program at a fixed version. A new version is a pull request that changes one line.

## Switching it on, and settings a person makes

The production path is enabled for every app that has a valid AWS role and `deploy/pod.yaml`. A failed stability watch rolls back automatically.

**This repo is public.** These settings make that safe:

1. **Two rules for `main`** (Settings, Rules). "main: only from staging": a pull request with the checks `check` and `Main source is staging`, merge commits only, no force push, no
   deletion. On its bypass list: **deploy keys**, nothing else, because a release is pushed directly. "main: who may merge": only the people on its bypass list, and deploy keys.
   Don't add the older kind of rule (Settings, Branches) for `main` here: it knows no exception for deploy keys, so no release could be recorded.
   Do not allow squash or rebase merges for release pull requests because the production workflow uses the second parent to identify the tested staging commit.
2. **Actions, General**: approval for **all external contributors**; the workflow token may only read; actions must be pinned to a full commit.
3. **Who may start a workflow**: GitHub allows it to people and Apps with write access. So keep that list short. AWS accepts the `main` and `staging` refs only.
4. No workflow here gives anything to a pull request: no secrets, no AWS, no `pull_request_target`.

**In every app repo** protect `main` in the same way: whoever can merge there can change production.

**Values**, best for the whole organization: variable `SILICON_AWS_REGION`, secret `SILICON_AWS_ACCOUNT` (not really secret, but this hides it in public logs).
Don't add GitHub "environments" to these jobs: they change the name under which AWS knows the job, and the sign-in fails.

**Keys**, each stored in AWS Parameter Store as a SecureString, and nowhere else:

| Name | What it is | May only |
|---|---|---|
| `/silicon/github/release-app` | GitHub App, installed on this repo. Permission: Actions, read and write | start workflows here |
| `/silicon/github/cluster-app` | GitHub App, installed on this repo and all app repos. Permissions: Contents, read; Commit statuses, read and write | let Argo CD read this repo and write the marks |
| `/silicon/github/record-key` | Deploy key of this repo, with write access | push releases to `main` here |

The two Apps are stored as `{"app_id": "...", "installation_id": "...", "private_key": "..."}`, and need no webhook. The deploy key is the private half of `ssh-keygen -t ed25519`.

**The cluster App is `silicon-infrastructure-cluster`** (since 30 December 2026), and it is installed only on the repos that need it. **A new app's repo must be added to it before the first release**: on GitHub, the
organization's settings, *GitHub Apps*, *Configure*. Without that, the cluster can't write the mark. The release then goes live and is watched inside the cluster, but GitHub never hears of it: the website isn't
published, and after an hour the run puts the version of before back. The commit's mark `silicon/production` must come from `silicon-infrastructure-cluster[bot]`, never from a person.

To replace the key: make a new one in the App's settings, store it in Parameter Store, run `setup.sh` again, and delete the old one.

Why not deploy keys everywhere? A deploy key is simpler, but it can only read and push one repo. It can't start a workflow or write a mark on a commit. And why not one App for all? Every app's
build can read the release App's key. With that key, nobody can change a file here.

**The cluster**: run `argocd/install/setup.sh` again after changes in `argocd/install/`. We install Argo CD ourselves, because AWS's managed one stops every update after
[120 seconds, and that can't be changed](https://docs.aws.amazon.com/eks/latest/userguide/argocd-comparison.html). Ours needs up to an hour, because watching is part of the update.
