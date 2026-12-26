#!/usr/bin/env python3
"""Works out the monthly cost table in COSTS.md.   python3 costs/calculate.py [us-east-1 | ap-south-1]

Prices are AWS list prices without tax and without discounts, read on 2026-12-26 from AWS's public price files.
Change an amount below when the setup changes, run it, and paste the table into COSTS.md."""
import sys

HOURS = 730  # AWS counts a month as 730 hours
PRICES = {  # us-east-1 (N. Virginia), ap-south-1 (Mumbai)
    "eks": (0.10, 0.10), "t4g.large": (0.0672, 0.0448), "auto t4g.large": (0.00806, 0.00538), "gp3 GB": (0.08, 0.0912),
    "nat hour": (0.045, 0.056), "nat GB": (0.045, 0.056), "alb": (0.0225, 0.0239), "lcu": (0.008, 0.008), "ipv4": (0.005, 0.005),
    "db.t4g.medium two zones": (0.129, 0.167), "db.t4g.medium": (0.065, 0.084), "db.t4g.small": (0.032, 0.042),
    "db GB two zones": (0.23, 0.262), "db GB": (0.115, 0.131), "secret": (0.40, 0.40), "ecr GB": (0.10, 0.10), "s3 GB": (0.023, 0.025),
    "logs GB": (0.50, 0.67), "alarm": (0.10, 0.10), "valkey micro": (0.0128, 0.016), "out GB": (0.09, 0.1093),
}
SETUPS = {
    "Production": dict(nodes=4, disk=80, db="db.t4g.medium two zones", db_gb=50, db_price="db GB two zones", secrets=27, ecr=20, s3=100, logs=20, alarms=20, nat_gb=50, lcu=1, valkey=1),
    "Staging": dict(nodes=2, disk=80, db="db.t4g.small", db_gb=20, db_price="db GB", secrets=25, ecr=0, s3=5, logs=5, alarms=5, nat_gb=10, lcu=0.1, valkey=0),
}


def table(region):
    i = ("us-east-1", "ap-south-1").index(region)
    p = {k: v[i] for k, v in PRICES.items()}
    out = {}
    for name, s in SETUPS.items():
        out[name] = [
            ("Kubernetes itself (EKS)", p["eks"] * HOURS),
            (f"{s['nodes']} servers t4g.large", s["nodes"] * p["t4g.large"] * HOURS),
            ("AWS looks after the servers (Auto Mode)", s["nodes"] * p["auto t4g.large"] * HOURS),
            (f"Disks of the servers, {s['disk']} GB each", s["nodes"] * s["disk"] * p["gp3 GB"]),
            (f"Database, {s['db'].replace(' two zones', ', a second one ready in another zone')}, {s['db_gb']} GB", p[s["db"]] * HOURS + s["db_gb"] * p[s["db_price"]]),
            ("Way out to the internet (NAT)", p["nat hour"] * HOURS + s["nat_gb"] * p["nat GB"]),
            ("Load balancer", (p["alb"] + s["lcu"] * p["lcu"]) * HOURS),
            ("3 public addresses", 3 * p["ipv4"] * HOURS),
            ("Secrets, images, files, logs, alarms", s["secrets"] * p["secret"] + s["ecr"] * p["ecr GB"] + s["s3"] * p["s3 GB"] + s["logs"] * p["logs GB"] + s["alarms"] * p["alarm"]),
        ] + ([("Valkey for Space Station, smallest size", p["valkey micro"] * HOURS)] if s["valkey"] else [])
    return out


if __name__ == "__main__":
    t = table(sys.argv[1] if len(sys.argv) > 1 else "us-east-1")
    for name, rows in t.items():
        print(f"\n| {name} | US dollars a month |\n|---|---:|")
        for label, cost in rows:
            print(f"| {label} | {cost:.0f} |")
        print(f"| **{name} together** | **{sum(c for _, c in rows):.0f}** |")
    print(f"\nBoth together: {sum(c for rows in t.values() for _, c in rows):.0f}")
