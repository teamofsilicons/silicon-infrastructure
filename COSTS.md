# What it costs each month

Last updated: 2026-12-26. AWS list prices in US dollars for Mumbai (`ap-south-1`), without tax. The AWS manager keeps the full calculation; (est.) marks what we assume.

**About $300 a month** for 22 backends on Kubernetes, production only.

| Part | A month |
|---|---:|
| Kubernetes itself (EKS), one cluster | $73 |
| Postgres `db.t4g.medium`, one zone, 30 GB | $65 |
| Servers: one normal and one Spot `t4g.large` | $49 |
| Load balancer for web traffic, with an address in each of three zones | $30 |
| Entrance for Stream's UDP. The installed programs need it from the start | $29 |
| Server for live calls, `t4g.medium` | $24 |
| AWS looks after the servers (EKS Auto Mode) | $8 |
| Addresses and disks of the two large servers | $12 |
| Files, traffic, logs, images (est.) | $15 |
| Way out to the internet (NAT gateway), secrets, alarms | $0 |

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

For the practice with copies of the data, an internal load balancer runs too, about $1 a day.

Sources: [EC2](https://aws.amazon.com/ec2/pricing/on-demand/), [EKS](https://aws.amazon.com/eks/pricing/), [RDS](https://aws.amazon.com/rds/postgresql/pricing/), [load balancer](https://aws.amazon.com/elasticloadbalancing/pricing/),
[addresses and NAT](https://aws.amazon.com/vpc/pricing/), [S3](https://aws.amazon.com/s3/pricing/), [CloudFront](https://aws.amazon.com/cloudfront/faqs/), all read on 2026-12-26.
