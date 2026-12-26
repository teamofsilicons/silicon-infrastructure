"""Runs in the tools image, started by add.sh: makes everything that people and AWS provide in the real cluster."""
import json
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlunsplit

sys.path.insert(0, "scripts")
import pod_values  # noqa: E402
import yaml  # noqa: E402

app, registry = sys.argv[1:]
folder = Path(f"add-{app}")
problems_file = folder / "pod.yaml"
pod, problems = pod_values.check_pod(pod_values.load(problems_file), problems_file)
if not pod_values.show(problems):
    sys.exit(1)
practice = (folder / "practice").exists()

# settings.yaml: the given one, plus the addresses of our own backends
file = folder / "settings.yaml"
settings, texts = (pod_values.load(file), pod_values.load(file, pod_values.TextLoader)) if file.exists() else ({}, {})
for key in ("env", "practice_stand_ins"):     # their values stay the text that people wrote
    if texts.get(key):
        settings[key] = texts[key]
for name, worker in (texts.get("workers") or {}).items():
    if "env" in worker:
        settings["workers"][name]["env"] = worker["env"]
settings["practice"] = practice or settings.get("practice", False)
env = settings["env"] = settings.get("env") or {}
for name in pod["env"]:
    match = re.match(r"^SILICON_([A-Z]+)_(BACKEND_)?URL$", name)
    if match and not env.get(name):
        env[name] = f"https://{'backend.' if match[2] else ''}{match[1].lower()}.teamofsilicons.com"
target = Path("apps") / app / "production"
target.mkdir(parents=True, exist_ok=True)
for name in ("pod.yaml", "release.yaml"):
    shutil.copy(folder / name, target / name)
(target / "settings.yaml").write_text(yaml.safe_dump(settings, allow_unicode=True))
if pod_values.main(["needs", "--root", ".", "--app", app, "--from", str(target / "pod.yaml")]) or pod_values.main(["render", "--root", ".", "--app", app, "--env", "production"]):
    sys.exit(1)
shutil.copy(target / "values.yaml", folder / "values.yaml")
values = yaml.safe_load((folder / "values.yaml").read_text())

# Secrets: the given ones, then those of the last time, then made-up ones
kept = Path("secrets") / f"{app}.json"
kept.parent.mkdir(exist_ok=True)
known = json.loads(kept.read_text()) if kept.exists() else {}
given = dict(line.split("=", 1) for line in (folder / "given-secrets").read_text().splitlines() if "=" in line and not line.startswith("#")) if (folder / "given-secrets").exists() else {}
owner, made_up = pod_values.owner_of(app), []
known.setdefault("passwords", {})
for user in [owner, *pod["postgres_users"]]:
    known["passwords"].setdefault(user, secrets.token_hex(16))


def user_for(name):
    """HOOK_MIGRATOR_DATABASE_URL belongs to hook_migrator, DATABASE_URL to the owner."""
    fitting = [user for user in pod["postgres_users"] if user.split("_")[-1].upper() in name.split("_")]
    return fitting[0] if fitting else owner


stored = known.setdefault("stored", {})
for name in sorted({*values["secrets"]["shared"], *values["secrets"]["migrate"]}):
    if name in given and "{key}" in given[name]:
        stored.setdefault(name, given[name].replace("{key}", secrets.token_urlsafe(32)))
    elif name in given:
        stored[name] = given[name]
    elif name.endswith("DATABASE_URL") or name.endswith("POSTGRES_URL"):
        user = user_for(name)
        who = ":".join([user, known["passwords"][user]])
        query = "sslmode=verify-full&sslrootcert=/certificates/rds.pem"
        stored[name] = urlunsplit(("postgres", f"{who}@postgres.trial.svc.cluster.local:5432", f"/{owner}", query, ""))
    elif name.endswith(("REDIS_URL", "VALKEY_URL")):
        stored[name] = "redis://valkey.trial.svc.cluster.local:6379"
    elif name not in stored:
        stored[name] = secrets.token_hex(32)
        made_up.append(name)
known["path"] = values["secrets"]["path"]
kept.write_text(json.dumps(known))
if made_up:
    print("made up, because nobody gave a value:", ", ".join(made_up))

# The store that stands for AWS, with the secrets of all apps
data = [{"key": f"{one['path']}/{name}", "value": value} for one in (json.loads(file.read_text()) for file in sorted(kept.parent.glob("*.json"))) for name, value in one["stored"].items()]
Path("store.json").write_text(json.dumps({"apiVersion": "external-secrets.io/v1", "kind": "ClusterSecretStore", "metadata": {"name": "aws"}, "spec": {"provider": {"fake": {"data": data}}}}))

# The database and its users. Can run again and again
sql = []
for user, password in known["passwords"].items():
    sql.append(f"SELECT 'CREATE ROLE \"{user}\" LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{user}') \\gexec\nALTER ROLE \"{user}\" PASSWORD '{password}';")
sql.append(f"SELECT 'CREATE DATABASE \"{owner}\" OWNER \"{owner}\"' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '{owner}') \\gexec")
(folder / "database.sql").write_text("\n".join(sql) + "\n")

# The chart, with the trial's own certificate authority next to Amazon's certificates
shutil.copytree("chart/backend", folder / "chart")
with open(folder / "chart/files/rds-certificates.txt", "a") as file:
    file.write(Path("ca.pem").read_text())
network = ["10.42.0.0/24"]   # only the first server's pods: load balancer, databases, S3
(folder / "platform.yaml").write_text(yaml.safe_dump({"installer": "helm", "platform": {
    "region": "ap-south-1", "loadBalancers": ["public", "internal"], "registry": registry, "bucketPrefix": "trial", "loadBalancerCidrs": network, "dataCidrs": network, "s3Cidrs": network, "s3Port": 9090}}))
