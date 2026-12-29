# pod_values.py

Last updated: 2026-12-26

Checks the `deploy/pod.yaml` of a project and turns it into the input of our Helm chart. It needs Python 3 and PyYAML.

```bash
scripts/pod_values.py check ../silicon-hook/deploy/pod.yaml             # is this file right?
scripts/pod_values.py needs --app hook --from ../silicon-hook/deploy/pod.yaml   # what the app may have on AWS. A person looks at the change
scripts/pod_values.py render --app hook --env production                # writes apps/hook/production/values.yaml
scripts/pod_values.py render --all --check                              # is every values.yaml up to date?
python3 -m unittest discover -s scripts/tests                           # its own tests
```

## look.mjs

Opens live pages in a real browser, without any sign-in, and lists what fails there: `node scripts/look.mjs FOLDER https://<app>.teamofsilicons.com/ --press "Log in"`. Use it after every release. Its first lines say what the answers mean.

## Files of an app

| File in `apps/<app>/` | Written by | What it holds |
|---|---|---|
| `needs.yaml` | `needs`, looked at by a person | What the app may have on AWS. `render` stops when `pod.yaml` asks for more |
| `production/pod.yaml` | The deploy workflow | Copy of the project's `deploy/pod.yaml` at the released commit |
| `production/release.yaml` | The deploy workflow | Image digests and commit. `back: true` when we go back to an older version: then `migrate` doesn't run |
| `production/settings.yaml` | A person | Everything only we decide, see below |
| `production/values.yaml` | `render` | The chart's input. Never edit it |

## settings.yaml

| Key | What it does |
|---|---|
| `env` | A value for every name in the `env` part of `pod.yaml`, except names under `optional`, bucket names and what the infrastructure fills in |
| `workers.<name>.env` | The same for a worker's own `env` |
| `move_data` | Only with `paused`, on the day the app moves: its own program for the old server's files. `commands` (one after the other, the files are in `/old`), and if needed `env`, `secrets` (new name: secret), `from_store` (private settings only it reads), `size`, `room` (2Gi) and `before_migrate: true`. How: [move/README.md](../move/README.md) |
| `from_store` | Names from the `env` part of `pod.yaml` whose value comes from the Parameter Store like a secret: because it is private (this repo is public), or because it must be exactly today's |
| `env_unlisted` | Values for names that `pod.yaml` doesn't mention, but the program reads, such as a switch for practice copies |
| `from_store_unlisted` | The same for names that `pod.yaml` doesn't mention, but the program reads |
| `optional_secrets` | Optional secrets that have a value in the Parameter Store. The others are left out |
| `scale`, `size`, `workers.<name>.scale` and `.size`, `jobs.<name>.schedule`, `.size` and `.suspend` | Replace what `pod.yaml` says |
| `cpu_request` | The part of a processor each program reserves, if 25m is not right for this app |
| `own_valkey` | true: with `valkey: true` in `pod.yaml`, a small Valkey in the cluster instead of one from AWS. Its address is `<app>-valkey:6379` |
| `secrets_version` | Raise it by one after changing a secret's value. New copies then start with the new value |
| `public_load_balancer` | true: `needs.tcp` and `needs.udp` get a load balancer of their own (Stream) |
| `paused` | true: only `migrate` runs, everything else stays at 0 copies. For `move-data` before the server starts. Taking the line away starts everything |
| `practice`, `practice_stand_ins`, `practice_ting` | See "Practice copies" in `chart/README.md` |

**Addresses of our own apps** (`SILICON_<APP>_BACKEND_URL`, `SILICON_<APP>_URL`) stand only in `chart/backend/files/addresses.yaml`. Every pod gets the whole list, so
they have no value in `settings.yaml`. Only a practice copy may use another one, through `practice_stand_ins`.

Filled in by the infrastructure, so never in `settings.yaml`: `TRUSTED_PROXY_NETWORKS`, `AWS_REGION`, `AWS_EC2_METADATA_DISABLED`, `PEERS_HOST`, `POD_IP`,
`POD_NAME` and `HOST_IP`.

## Limits

512 MB per request, 660 seconds to stop, and 30 seconds with `update: stop_first`. The exceptions are in `EXCEPTIONS` at the top of the script: Extend (1024 MB),
Briefcase (5120 MB), and Ring's programs on the servers for calls (18000 seconds).
