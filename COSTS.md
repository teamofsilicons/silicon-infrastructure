# What it costs each month

> **Out of date.** This was written for two clusters and NAT gateways. Now there is one cluster and no NAT gateway. The AWS manager calculates the new price in `AWS-OPTIMIZATION.md`, and this page follows.

Last updated: 2026-12-26. AWS list prices in US dollars for `us-east-1` (N. Virginia), without tax and without discounts.

**About $830 a month for both environments: about $530 for production and $300 for staging.** This is an estimate for the smallest setup that I would call safe.
On top come the servers for the special cases (below) and, for at least 30 days after the move, everything that runs today. What we pay today is not in here: I have
no access to the bill.

<!-- tables -->
| Production | US dollars a month |
|---|---:|
| Kubernetes itself (EKS) | 73 |
| 4 servers t4g.large | 196 |
| AWS looks after the servers (Auto Mode) | 24 |
| Disks of the servers, 80 GB each | 26 |
| Database, db.t4g.medium, a second one ready in another zone, 50 GB | 106 |
| Way out to the internet (NAT) | 35 |
| Load balancer | 22 |
| 3 public addresses | 11 |
| Secrets, images, files, logs, alarms | 27 |
| Valkey for Space Station, smallest size | 9 |
| **Production together** | **529** |

| Staging | US dollars a month |
|---|---:|
| Kubernetes itself (EKS) | 73 |
| 2 servers t4g.large | 98 |
| AWS looks after the servers (Auto Mode) | 12 |
| Disks of the servers, 80 GB each | 13 |
| Database, db.t4g.small, 20 GB | 26 |
| Way out to the internet (NAT) | 33 |
| Load balancer | 17 |
| 3 public addresses | 11 |
| Secrets, images, files, logs, alarms | 13 |
| **Staging together** | **296** |

Both together: 825
<!-- end -->

## What makes it cheaper or more expensive

| Choice | Difference a month | My advice |
|---|---:|---|
| Staging in the same cluster as production | about -$135, or -$195 if one server less is enough | No. A mistake in staging could then stop production, and we could not try out updates of Kubernetes first |
| Production database without the second one | about -$53 | No. It is what keeps every app alive when one zone breaks |
| A second NAT, one per zone | about +$37 | Later. With one, a broken zone cuts the way out for all until it is back |
| Fixed prices for a year (Savings Plan, reserved database) | not worked out | After two months, when we know the real use |
| Planning less processor per pod (50m instead of 100m) | 1 or 2 servers less, -$61 each | Yes, after measuring in staging. It is the biggest lever: at rest our programs use far less than they reserve |

**When many people come:** more pods first use the free room. Each further server costs about $61 a month, or $0.08 an hour, and goes away again when it is quiet.

**Why four servers:** 23 backends with 2 copies each reserve 4.6 processors, workers and the shared programs about 1 more. One `t4g.large` has 2. With four, one may
break and nearly everything still fits.

## Special cases

| What | A month | Note |
|---|---:|---|
| Call server for Ring: `t4g.small`, 20 GB, public address | about $18 | Like today |
| Relay for Stream, until it moves into pods | about $18 | Like today |
| ClickHouse for Space Station: `t4g.large`, 128 GB | about $59 | From its template. It ran on a smaller one when its manager last looked |
| UDP load balancer for Stream, later | about $24 | Instead of its relay server |

## Not in the numbers
- **Traffic to the internet:** $0.09 per GB. The free amount and our real traffic are not verified. Calls and streams are the part that can grow.
- **Bursts:** `t4g` servers may use 30% of their processors all the time. Above that AWS charges
  $0.04 per processor hour (same EC2 price file; the 30% are not verified). One server at full speed all month would add about $41.
- Backups beyond the free amount ($0.095 per GB), files beyond 100 GB ($0.023 per GB), Vercel, GitHub, OpenAI and other companies.
- GitHub: building is free in our public repos. This repository is private and its short checks use the free minutes; how many we have is not verified.

## Other regions
The same setup costs about $780 in Mumbai (`ap-south-1`): servers are a third cheaper there, databases and traffic are more expensive. Almost all of our data
is in the US today (`us-east-1` and `us-east-2`; Ring in `us-west-1`, Stream in `us-west-2`).

## Where the prices come from
AWS's public price files, read on 26 December 2026 without an account. A month has 730 hours. Amounts are in `costs/calculate.py`; `costs/make.sh` makes the tables again.

| Price | Source | State of the file |
|---|---|---|
| Kubernetes $0.10 an hour, Auto Mode for `t4g.large` $0.00806 an hour | [AmazonEKS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEKS/current/us-east-1/index.csv) | 15 December |
| `t4g.large` $0.0672 an hour | [EC2 price page](https://aws.amazon.com/ec2/pricing/on-demand/), its data file | 24 December |
| Disk $0.08 per GB, NAT $0.045 an hour and per GB | [AmazonEC2](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/us-east-1/index.csv) | read 26 December |
| Database `db.t4g.medium` in two zones $0.129 an hour, disk $0.23 per GB | [AmazonRDS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/us-east-1/index.csv) | 18 December |
| Load balancer $0.0225 an hour, plus $0.008 per unit | [AWSELB](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSELB/current/us-east-1/index.csv) | 10 December |
| Public address $0.005 an hour | [AmazonVPC](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/us-east-1/index.csv) | 14 December |
| Secret $0.40 each | [AWSSecretsManager](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSSecretsManager/current/us-east-1/index.csv) | 10 December |
| Images $0.10, files $0.023, logs $0.50 per GB, alarm $0.10 each | [ECR](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECR/current/us-east-1/index.csv), [S3](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/us-east-1/index.csv), [CloudWatch](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/us-east-1/index.csv) | 10, 14 and 17 December |
| Valkey, smallest, $0.0128 an hour | [ElastiCache](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonElastiCache/current/us-east-1/index.csv) | 24 December |

**Guessed, not measured:** how much is stored, logged and sent, and that four servers are enough. Staging will show it.
