"""Turns pods/<app>.yaml (the project's own deploy/pod.yaml) and apps/<app>.py (made-up values) into settings."""
import os
import yaml
from . import base


def pod(app):
    f = base.ROOT / "pods" / (app + ".yaml")
    return yaml.safe_load(f.read_text()) if f.exists() else None


def names(value):
    if not value:
        return []
    if isinstance(value, dict):
        return list(value)
    return [next(iter(v)) if isinstance(v, dict) else v for v in value]


def db_user(key, user):
    """The infrastructure's rule: a short name gets the app's name in front, a name with _ is used as it is."""
    return user if "_" in user else f"{key}_{user}"


def copies(p):
    """One of each, as production starts. SST_COPIES=2 starts two wherever deploy/pod.yaml allows it."""
    return max(1, min(int(os.environ.get("SST_COPIES") or 1), int((p.get("scale") or {}).get("max") or 2)))


class Values:
    """What apps/<app>.py gets to work with: c.db(), c.secret("X"), c.url("ting") ..."""

    def __init__(self, app, pod_):
        self.app, self.pod = app, pod_
        self.app_id, self.app_secret = base.app_id(app), base.app_secret(app)
        self.key = base.app_id(app).replace("-", "_")
        self.url, self.site, self.region = base.url, base.site, base.REGION
        self.id_of, self.secret_of = base.app_id, base.app_secret

    def secret(self, name, kind="text"):
        return base.secret(f"{self.app}:{name}", kind)

    def if_listed(self, name, value):
        """For a setting that comes with a later version: versions whose deploy/pod.yaml does not list it yet run without it."""
        return value if name in names(self.pod.get("env")) + names(self.pod.get("secrets")) else None

    def shared(self, name, kind="text"):
        """A secret that two backends know. Both use the same name."""
        return base.secret("shared:" + name, kind)

    def db(self, user=None, params="?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt"):
        """The address of this app's database, with TLS as on AWS. user: one of needs.postgres_users, else the owner."""
        u = db_user(self.key, user) if user else self.key
        if user and u not in [db_user(self.key, x) for x in names(self.pod["needs"].get("postgres_users"))]:
            raise ValueError(f"deploy/pod.yaml of {self.app} has no database user {u}")
        return f"postgres://{u}:{base.secret('pg:' + u, 'hex')}@sst-postgres:5432/{self.key}{params}"

    def webhook_secret(self):
        """The secret with which Accounts signs its webhooks to this app. Accounts makes it, so Accounts must run already."""
        from .people import webhook_secret
        return webhook_secret(self.app)

    def local(self, app):
        """http://localhost:... in front of another backend, for programs that ignore the system's certificates. Needs "via_localhost": [app] in APP."""
        return f"http://localhost:{base.local_port(app)}"

    def bucket(self, name):
        return f"sst-{self.app}-{name}"


def buckets(app, pod_):
    return [f"sst-{app}-{f['name'] if isinstance(f, dict) else f}" for f in (pod_.get("needs") or {}).get("files") or []]


def address(name):
    """SILICON_TING_BACKEND_URL and SILICON_TING_URL mean the same everywhere, so apps/<app>.py need not repeat them."""
    for a in base.APPS:
        x = "SILICON_" + a.upper()
        if name in (x + "_BACKEND_URL", x + "_URL"):
            return base.url(a) if name.endswith("_BACKEND_URL") else base.site(a)


# What the cluster itself gives every pod, so no pod.yaml has to name it.
def cluster(pod_):
    n = pod_.get("needs") or {}
    always = {"TRUSTED_PROXY_NETWORKS": "11.77.0.0/16",  # the door stands for the load balancer
              "NODE_EXTRA_CA_CERTS": "/etc/ssl/certs/ca-certificates.crt"}  # programs on Node trust only their own list, plus this
    if n.get("files") or n.get("aws"):
        return always | {"AWS_REGION": base.REGION, "AWS_ACCESS_KEY_ID": "made-up", "AWS_SECRET_ACCESS_KEY": "made-up", "AWS_EC2_METADATA_DISABLED": "true"}
    return always


def settings(app):
    """(for the server, for migrate, problems). Only names that deploy/pod.yaml lists are passed on."""
    p = pod(app)
    d = base.definition(app)
    c = Values(app, p)
    given = {k: str(v) for k, v in (d["settings"](c) if d.get("settings") else {}).items() if v is not None}
    for f in (p.get("needs") or {}).get("files") or []:
        if isinstance(f, dict) and f.get("env"):
            given.setdefault(f["env"], f"sst-{app}-{f['name']}")
    listed = names(p.get("env")) + names(p.get("secrets"))
    listed += [f["env"] for f in (p.get("needs") or {}).get("files") or [] if isinstance(f, dict) and f.get("env")]
    only_migrate, optional = names(p.get("migrate_secrets")), names(p.get("optional"))
    server, problems = {}, []
    for n in listed:
        if n in given:
            server[n] = given[n]
        elif n not in optional and address(n):
            server[n] = address(n)
        elif n not in optional and n not in only_migrate and n not in cluster(p):
            problems.append(f"no value for {n}, which deploy/pod.yaml lists as needed")
    unlisted = {k: v for k, v in given.items() if k not in listed and k not in only_migrate}
    workers = {n for w in p.get("workers") or [] for n in (list(w["secrets"].values()) if isinstance(w.get("secrets"), dict) else []) + names(w.get("env"))}
    unlisted = {k: v for k, v in unlisted.items() if k not in workers and k not in cluster(p)}   # a worker's own secrets: programs() gives them to it
    allowed = d.get("not_in_pod_yaml", [])
    for n in unlisted:
        if n in allowed:
            server[n] = given[n]
            base.finding(app, f"{n} is needed but missing in deploy/pod.yaml")
        else:
            problems.append(f"apps/{app}.py sets {n}, but deploy/pod.yaml does not list it (left out)")
    migrate = {k: v for k, v in server.items()} | {n: given[n] for n in only_migrate if n in given}
    return cluster(p) | server, cluster(p) | migrate, problems


def worker_env(app, name):
    """What only this worker gets: workers[].env of deploy/pod.yaml."""
    w = next((w for w in pod(app).get("workers") or [] if w["name"] == name), {})
    if not w.get("env"):
        return {}
    given = base.definition(app)["settings"](Values(app, pod(app)))
    return {n: str(given[n]) for n in names(w["env"]) if given.get(n) is not None}


def mb(size, default):
    s = str(size or default)
    return int(float(s[:-2]) * {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024}[s[-2:]])


def commit(app):
    """The commit that build.sh built and wrote into the first line of pods/<app>.yaml."""
    f = base.ROOT / "pods" / (app + ".yaml")
    return f.read_text().split("\n", 1)[0].split()[-1] if f.exists() else "none"


def programs(app):
    """The server and its workers: [(name, image, command, size, health, settings or None)]. health: True, False, or the port that has to be open"""
    p = pod(app)
    out = [("", f"sst/{app}:{commit(app)}", p["serve"], p.get("size") or {}, True, None)]
    for w in p.get("workers") or []:
        image = f"sst/{app}:{commit(app)}"
        if w.get("dockerfile"):
            tag = w["dockerfile"].lower().replace("/", "-").removesuffix("dockerfile").rstrip("-")
            image = f"sst/{app}-{tag}:{commit(app)}"
        health = w.get("health", False)
        if health == "port":  # the cluster only looks whether the first inner port is open
            health = int(w["inner_ports"][0])
        out.append((w["name"], image, w["command"], w.get("size") or {}, health, w.get("secrets")))
    return out
