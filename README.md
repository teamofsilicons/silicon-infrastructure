# Silicon infrastructure

Last updated: 2026-12-29

Everything that describes where and how the backends of all Silicon projects run: the servers and databases on AWS, the Kubernetes setup, and the automatic
deploys. **State: production is running.** A merge into an app's `main` goes live by itself once that app's `SILICON_DEPLOYS` is `on`. There is no staging cluster: the branch `staging` tests and stores
images, and nothing runs from it.

New to this? Start with [EXPLAINED.md](EXPLAINED.md). It is one page without technical words.

| Page | What it answers |
|---|---|
| [EXPLAINED.md](EXPLAINED.md) | What is a pod, what starts more of them, where is the central file |
| [COSTS.md](COSTS.md) | What it costs each month, and what makes it more |
| [ALL-PROJECTS.md](ALL-PROJECTS.md) | What every project needs before it goes live: rules, checks, and what may differ |
| [DEPLOYS.md](DEPLOYS.md) | What happens from a merge to production, and how to go back |
| [FINAL-DEPLOYMENT.md](FINAL-DEPLOYMENT.md) | The steps of the final deployment in order, with the way back for each |
| [MOVE-PLAN.md](MOVE-PLAN.md) | How each project moves without losing data |
| [SPECIAL-CASES.md](SPECIAL-CASES.md) | Ring, Stream, and converters |
| [terraform/README.md](terraform/README.md) | The AWS part, certificates, and why EKS Auto Mode |
| [CONTRACT.md](CONTRACT.md) | Names and rules that all parts keep to |

## Folders

| Folder | What is in it |
|---|---|
| `apps/` | One folder per app: what it may have, its settings, and which version runs |
| `chart/backend/` | The one description of "a backend" that all apps share |
| `scripts/` | Checks a project's `deploy/pod.yaml` and fills the chart with it |
| `terraform/` | AWS: network, servers, databases, storage, rights |
| `platform/` | The shared programs inside each cluster |
| `argocd/` | What keeps the cluster the same as this repository |
| `.github/workflows/`, `deploys/` | The deploy workflow that all app repos call. Public repos can only call it when this repository is public too |
| `move/` | Copies databases and proves that nothing is missing: [move/README.md](move/README.md) |
| `sample-app/`, `tests/` | A small program and the tests. None needs an AWS account |

## Rules
- Changes go through a pull request. Argo CD brings what is on `main` into the cluster.
- Nothing private in here: no secrets, account numbers, server addresses or names of live resources. They are settings outside this repository.
- An app can't give itself rights on AWS. A person approves `apps/<app>/needs.yaml`.

## Testing
Each folder in `tests/` has a `RESULTS.md` that says what was really tested and what was not. Heavy tests run with `tests/remote.sh` (Saket's Mac) or `tests/github.sh` (GitHub).
