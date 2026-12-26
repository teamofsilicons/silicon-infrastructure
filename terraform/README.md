# Terraform: everything we have on AWS

Terraform reads these files and makes AWS look like them. One person runs it by hand, looks at the plan, and then says yes.
Which apps there are, and what each may have, comes from `apps/*/needs.yaml`. A new app needs no change here.

| Folder | What it makes | Costs |
|---|---|---|
| `state-bucket` | One bucket where Terraform keeps its notes (the "state") | cents |
| `production/1-base` | Network, image stores, file buckets, one AWS role per app, GitHub's sign-in, certificates, budget alarm | cents |
| `production/2-cluster` | Kubernetes, Postgres, roles of the helper programs, logs, alarms | every month |
| `production/3-names` | Off. Names that only work inside our network, for the practice before a move | 50 cents a name |
| `production/4-checker` | The private way to the old package checker in another region. Not used any more since `9-checker` runs, goes away soon | nothing |
| `production/5-functions` | Off. Two small programs that AWS runs only when asked: previews for Briefcase, smaller videos for Browser | cents |
| `production/6-sign-ins` | Off. Tables where 13 of our websites at Vercel remember who is signed in | cents |
| `production/7-helper` | Off. A small server in the old region that reads the old databases on RDS. Only for the days of the move | less than 1 cent an hour |
| `production/8-small-server` | One small server for older programs of ours outside the cluster, on the shared Postgres | about $13 a month |
| `production/9-checker` | The server that checks Linux packages for Apps, locked away in a network of its own. It takes the place of `4-checker` | about $15 a month |
| `production/10-beetle` | Beetle's server, made from an image of its old one. Users' AIs run programs on it, so it can't reach our private network | about $62 a month with 200 GB and `m6a.large` |
| `production/11-uploads` | Where the website for developers puts large files for a day, until Apps has them | cents |
| `production/12-small-files` | The files of the older programs on the small server. It may read and write them, but not delete | about $2 a month for 87 GB |
| `backups` | One private bucket for copies that stay. Used twice: `purpose` says what for, and each has its own state | 2.5 cents a GB |
| `modules/` | The building blocks of the folders above | |

The servers themselves and the load balancers are not here. The cluster makes them, after the settings in `platform/`.

## How to run it

You need Terraform 1.11 or newer and a sign-in to our AWS account. Private values go into files that Git ignores.

1. **Once: the bucket for the state.** In `state-bucket`: copy `settings.example.tfvars` to `settings.auto.tfvars`, fill in a name nobody else has,
   then `terraform init` and `terraform apply`. Copy `state.example.tfvars` to `state.tfvars` and put in the same name.
2. **`production/1-base`**: copy `settings.example.tfvars` to `settings.auto.tfvars` and fill it in, then
   ```
   terraform init -backend-config=../../state.tfvars
   terraform plan -out=plan      # read it: only "add" is expected the first time
   terraform apply plan
   ```
3. **By hand at Namecheap:** `terraform output dns_records` lists one CNAME per address, older names (`also_hosts`) included. AWS then gives us the certificates, usually within minutes.
   Run `terraform apply` again, so that part 2 sees them. The records stay for ever, because each renewal needs them.
4. **`production/2-cluster`**: the same three commands. The cluster and the database take 10 to 20 minutes.
5. **By hand at Namecheap:** `terraform output dns_records_for_own_certificates`, for Stream's direct entrance.
6. **By hand: say yes in the mail from AWS** that each address in `alarm_emails` gets. Without that, no alarm arrives.
7. **Only if you want to see costs per tag:** switch on `project` in the Billing console under "Cost allocation tags". The budget works without it.
8. **By hand: the secrets.** Each one is a SecureString in Parameter Store: `/silicon/production/<app>/<NAME>`, for practice `/silicon/practice/<app>/<NAME>`.
   `move/new-database.sh` stores the database ones by itself. Terraform never makes, reads or sees a secret.
9. **Servers and Argo CD:** `argocd/install/setup.sh KUBECTL_CONTEXT`. It takes what it needs from the output `argocd_settings`. Run it again whenever
   that output changes, for example after a new certificate.
10. When the first app runs and the load balancer exists: set `load_balancer_ready = true` in `2-cluster` and apply again. That adds two alarms about errors.
    `terraform output dns_records_for_addresses` then lists the CNAME of each address. **Changing it at Namecheap is the last step of an app's move**, one app at a time.

**A new app:** its `needs.yaml` and its line in `github_subjects`, then steps 2 and 3, then 4 and 9. **Before you say yes, look for "destroy" or "replace" in the plan.**
Buckets, the cluster and the database refuse to be deleted by Terraform. An app whose `needs.yaml` disappears therefore stops the plan if it had files.

## Good to know

- **Only normal servers.** AWS also sells servers that it may take back after two minutes ("spot"). We never use them, for any project: the CTO's rule. On 26 December 2026
  one was taken back, and an app with one copy was away for 25 seconds. A test refuses them (`tests/argocd/check_platform.py`).
- **Settings that change the price** (all in `2-cluster/variables.tf`): `database_two_zones`, `database_class`, `public_addresses`, `internal_load_balancer`.
- **No NAT gateway.** Servers call out with their own public address. Nothing from the internet reaches them, except on servers for live calls, on
  7882-7892/udp, 3478/udp and 7881/tcp.
- **File buckets are all new**, private, in our own region, and keep old versions. Traffic between servers and buckets of our own region is free (S3 gateway
  endpoint). If a bucket ever has to stay where it is, `existing_buckets` gives an app access to it; from another region that traffic costs money.
- **Images:** the newest 20 of each program stay. Nothing is removed by age.
- **Old versions of files** stay 30 days, so that we can undo a mistake of ours (`old_versions_days`). In practice buckets they go after a day. An app that must
  delete for good, such as Briefcase, asks for `s3:ListBucketVersions` and `s3:DeleteObjectVersion`.
- **Files with an end** (`delete_after_days`): Extend's uploads after a day, Browser's recordings after 2 days, in the archive after 177. S3 rounds up twice, so 177 days
  and one day as an old version are together never more than the 180 days that Browser promises.
- **Rights over files** (`s3:...` in `needs.yaml`) only ever count for the app's own buckets. Any other right needs its exact target
  in `aws_resources`. While that is missing, the app gets everything else, Terraform warns, and `terraform output missing_rights` lists it.
- **Valkey** (Ring) runs as a normal pod. `valkey_on_aws = true` would make a server of AWS's own for it, which costs extra.
- **The migrate job's secrets:** the app's AWS role is refused reading them, because server and job share that role.
- **The budget** counts everything in our region: mails at $350 and $500, and when AWS expects more than $500. It counts before credits. After credits everything costs 0 today, and the alarm would never ring.
- **Staging later:** copy `production/` to `staging/`, change the names and the network (`10.31.0.0/16`). Nothing in production moves.

## Certificates: one per app

| Limit of AWS | Number | 22 apps now | 50 later |
|---|---|---|---|
| Names on one certificate | 10, up to 100 on request | 1, and older names | the same |
| Certificates on one load balancer | 1 + 25, more on request | fits | ask for 50 before the 27th |
| Rules on one load balancer | 100, more on request | 22 | 50 |
| Target groups on one load balancer | 100, fixed | 22 | 50 |

With one certificate for all, each new app would replace the certificate of all others, and a missing DNS record would hold up everybody.
During a move there is one more, `*.teamofsilicons.com` (`page_certificate` in `1-base`), so that our page addresses can show "We'll be back soon"
(`back_soon_page` in `2-cluster`). Both are off. Afterwards switch only the page off. The certificate is free, and AWS refuses to delete one that the load balancer still has.
Older names of an app (`also_hosts`, at most 9) are on the app's own certificate. AWS can't add a name to a certificate, so a new name later means a new certificate:
add them before the app moves.
Sources: [certificates](https://docs.aws.amazon.com/acm/latest/userguide/acm-limits.html), [load balancers](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/load-balancer-limits.html)

## Why EKS Auto Mode

| | Auto Mode (chosen) | Managed node groups with Karpenter |
|---|---|---|
| Servers, their updates, network, DNS, disks, load balancer program | AWS | We install and update each part |
| Kubernetes updates | We start them, AWS replaces the servers | We start them, and then update every part ourselves |
| ARM, `t4g` | Yes, from `t4g.medium` up (no nano, micro, small) | Every type |
| Life of a server | 21 days at most, replaced about weekly | As long as we like, but then we must patch it |
| Price in Mumbai | $3.93 a month for a `t4g.large`, $4.43 to $5.62 for `m6g` to `m8g`, about $13 for three | Nothing extra |
| Sign in to a server | Not possible | Possible |
| UDP load balancer | Yes, by its release notes. Not tried yet | Yes |

We take Auto Mode: about $13 a month saves us the care of six programs. We still do ourselves: start one Kubernetes update a year, look after what is in `platform/`,
the network and the apps. Sources: [Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/automode.html), [server types](https://docs.aws.amazon.com/eks/latest/userguide/automode-learn-instances.html),
[release notes](https://docs.aws.amazon.com/eks/latest/userguide/auto-change.html), [node groups](https://docs.aws.amazon.com/eks/latest/userguide/managed-node-groups.html)

**Live calls of up to 5 hours fit.** The pool gives a server 6 hours to end, only removes empty ones and has room for a second. AWS allows 21 days for
life plus ending together, which is 504 hours; we use 490 and 6 ([source](https://docs.aws.amazon.com/eks/latest/userguide/create-node-pool.html)).

**AWS also runs Argo CD for you.** We don't use it: it takes $0.03 an hour plus $0.0015 per app and hour, needs AWS Identity Center for sign-ins, and stops every update
after 120 seconds, while our database changes may take 15 minutes. It would remove one part and add another.
([needs](https://docs.aws.amazon.com/eks/latest/userguide/argocd-considerations.html), [limits](https://docs.aws.amazon.com/eks/latest/userguide/argocd-comparison.html), [price](https://aws.amazon.com/eks/pricing/))

## Not checked on a real cluster yet

1. **Landlock**, which locks in the converters of Calc, Write and Present. Bottlerocket, the system on the servers, has it switched on in its public source, but AWS
   doesn't say which build Auto Mode uses. Test it first. If it is missing: run the converter in a pod of its own without secrets and internet.
2. UDP through Auto Mode's own load balancer.
3. That 60 programs fit on one server.

## Checking changes

`tests/remote.sh --out .test-output/terraform -- 'sh tests/terraform/run.sh'` checks format, every folder, and about 30 tests against a pretend AWS, also with our real app files.
It needs no account. `LOCKS=1` in front writes the lock files again after a change of the provider's version.
