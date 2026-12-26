# The chart for all backends

Last updated: 2026-12-26

One chart for every backend. It gets three things: the app's `values.yaml` (from `scripts/pod_values.py`), `platform` values from Argo CD, and nothing by hand.
`backend/values.yaml` explains every value.

## What happens in an update

1. Settings, secrets and network rules. Their names end in a fingerprint, so the old copies keep their old ones.
2. `migrate`, once. If it fails, the update stops and the old version keeps working.
3. A new copy starts beside the old one. Only when `/readyz` answers 200, the old one gets no new requests, waits 10 seconds and stops.
   With `update: stop_first` the old one stops first, and nothing answers until the new one is ready.
4. A new version that isn't ready within 5 minutes counts as failed. The old copies are still there.

## Values that Argo CD must pass (`platform`)

| Value | When |
|---|---|
| `region`, `registry`, `loadBalancerCidrs` | Always. The chart stops without them |
| `bucketPrefix`, `bucketNames` | For apps with files. `bucketNames` only for buckets that are there already |
| `dataCidrs` | Always useful, needed for practice copies: the networks of Postgres and Valkey |
| `s3Cidrs` | For practice copies with files: the addresses of S3 from AWS's prefix list |
| `packageChecker` | Only for Apps: the address of the server that checks Linux packages, on port 4312. Without it Apps has no way there |
| `loadBalancers` | `[public]` without it |

## Addresses of our apps

`backend/files/addresses.yaml` holds all of them. Every pod gets the whole list. Changing one line restarts the pods of all apps, one copy after the other.

## Practice copies

`practice: true` in `settings.yaml` makes a copy that can't touch anything real:

- Its secrets come from `/silicon/practice/<app>/...`, its buckets are called `<prefix>-practice-<app>-<name>`, and its AWS rights belong to the ServiceAccount
  `<app>-practice`.
- No workers, no timed jobs, no public address, no ports for calls. `migrate` does run.
- It reaches only names (DNS), the databases, S3, and the load balancer inside our network, where the other practice copies are. Nothing on the internet.
- **It never gets the address of the real Ting,** but `https://ting.invalid`. So nobody real is notified, not even in the first moment of a pod, before its network rules
  count. To practise with a practice copy of Ting: `practice_ting: true`.
- `practice_stand_ins` in `settings.yaml` gives harmless values to the names that `pod.yaml` lists there.

What the network can't tell apart: the databases of real and practice apps are in the same networks. Only the password keeps them separate, so a practice secret must
never hold a real address.

## Without Argo CD

`installer: helm` turns the first steps into Helm hooks, so a plain `helm upgrade --install --wait` does the same in the same order. The trial cluster uses this
(`tests/cluster/`).

## Tests

`tests/chart/static.sh` needs only Docker and takes about a minute. The tests in a real cluster are in `tests/cluster/`, the last results in `tests/chart/RESULTS.md`.
