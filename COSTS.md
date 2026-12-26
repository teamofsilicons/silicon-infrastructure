# What it costs each month

Last updated: 2026-12-26. AWS list prices in US dollars for Mumbai (`ap-south-1`), without tax. The AWS manager keeps the full calculation; (est.) marks what we assume.

**$348 a month** for all 22 backends on Kubernetes, production only, with one copy of each app. Read by the AWS manager from what really runs, on the evening of the move.

| Part | A month |
|---|---:|
| Kubernetes itself (EKS), one cluster | $73 |
| Postgres `db.t4g.medium`, one zone, 30 GB | $65 |
| Three servers `t4g.large` (8 GB each): two for the apps, one for live calls. With AWS's fee for looking after them (EKS Auto Mode) | $110 |
| Their disks (34 GB each) | $9 |
| Load balancer for web traffic | $18 |
| Entrance for Stream's UDP. It is on from the start, because the installed programs know nothing else | $18 |
| 9 public addresses: three servers, and both entrances in three zones | $33 |
| 22 small zones for the names inside | $11 |
| Logs, files, images, alarms (est.) | $10 |
| Way out to the internet (NAT gateway) | $0 |

**Which servers are enough?**

| Servers | A month | |
|---|---:|---|
| Two `t4g.large` for the apps, one for calls | $348 | since 26 December |
| One `t4g.large` and one `t4g.medium` for the apps, a `t4g.medium` for calls | $311 | later, after one real call has been measured |
| One server for all apps | $284 | never: when it dies, everything is away |

- **The number of pods decides, not memory:** a `t4g.large` takes 33, a `t4g.medium` about 15, and 22 apps with their helpers need about 41.
- **Only normal servers.** The cheap ones that AWS may take back after two minutes ("spot") saved a few dollars and cost us 25 seconds without Apps in the
  first evening. The CTO ruled them out for every project.
- **For a year in advance** servers and Postgres would cost $37 to $49 less a month. Not before the sizes have stayed the same for a few weeks.

## What makes it more
- **The database first,** then traffic to users, then live calls. Servers come last. With 100 times today's use it would be about $4,800 a month (est.).
- **Traffic to the internet:** the first 100 GB each month are free, then $0.11 per GB from Mumbai. Example: 10,000 page views a day with 200 KB from our backends are 60 GB a month, so $0.
  500 GB of photos and recordings would be about $44; from there on they should go through CloudFront, where 1,000 GB a month are free.
- **Calls between our own backends** go through the load balancer and stay inside AWS. They cost cents: 10 million calls with 5 KB are 50 GB, so about $1 to $2.
- **To Vercel:** the same price as to any user. Pages that ask a backend for much and pass it on pay twice, once at AWS and once at Vercel.
- **Between the zones:** $0.01 per GB in each direction.

## What keeps it small
- A pod reserves only 25m (a fortieth of a core). It may use more when the server has time. This number decides how many servers we need.
- No NAT gateway. The servers have public addresses, and a closed firewall. With a NAT gateway ($36 more), one mistake in the firewall alone would not be enough to open them.
- One load balancer for all apps. Autoscaling has an upper limit for every app and for the servers.
- An alarm mail at 50, 80 and 100 % of $350, and when AWS expects more than that.

**During the move** some small things run too: an internal load balancer ($17 a month), the helper in the old region (less than 1 cent an hour) and Briefcase's restored database for a few hours. The old setup costs its usual price until the CTO says that it can go.

Sources: [EC2](https://aws.amazon.com/ec2/pricing/on-demand/), [EKS](https://aws.amazon.com/eks/pricing/), [RDS](https://aws.amazon.com/rds/postgresql/pricing/), [load balancer](https://aws.amazon.com/elasticloadbalancing/pricing/),
[addresses and NAT](https://aws.amazon.com/vpc/pricing/), [S3](https://aws.amazon.com/s3/pricing/), [CloudFront](https://aws.amazon.com/cloudfront/faqs/), all read on 2026-12-26.
