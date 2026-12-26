# Trial cluster

Last updated: 2026-12-26

A small Kubernetes cluster in Docker with everything a backend finds on AWS. Needs Docker and openssl, no AWS account. About two minutes to start.

```bash
tests/cluster/up.sh                                                          # start
tests/cluster/add.sh hook hook-image:latest ../silicon-hook/deploy/pod.yaml  # add or update a backend. Its options are at the top of the file
docker exec -i silicon-infra-chart-server kubectl get pods -A                # look
tests/cluster/down.sh                                                        # take everything away
```

`CLUSTER=name` in front of all commands makes a second one. The tests with the sample app: `tests/cluster/test.py`. GitHub runs them after every change
of the chart (`.github/workflows/cluster.yml`). The newest results: [RESULTS.md](RESULTS.md).

| On AWS | Here |
|---|---|
| Servers in two buildings | Three containers with k3s. `server` stands for the load balancer's and the databases' networks, `a` and `b` run the backends |
| Load balancers | Traefik, one for `alb` and one for `alb-internal`, with a certificate that only this cluster trusts |
| Private DNS | `*.teamofsilicons.com` is the inner load balancer, inside the cluster only. Nothing here reaches our real backends by name |
| RDS | Postgres 18 with TLS. `add.sh` makes the database, its users and their addresses |
| Parameter Store | The real secrets operator with a made-up store |
| S3, ElastiCache | s3mock (`http://s3.trial.svc.cluster.local:9090`) and Valkey, unless `PARTS=""` |
| cert-manager | Only with `PARTS="certificates"`, needed by Stream |

- A program that calls another backend must trust the trial's certificate authority. It is the last one in `/certificates/rds.pem`: set `SSL_CERT_FILE` to that file if the program reads it.
- Everything is lost when the cluster is taken away.
