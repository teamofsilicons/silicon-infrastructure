#!/usr/bin/env python3
"""Checks deploy/pod.yaml files and turns them into the input of the Helm chart.

  pod_values.py check FILE...                      is this pod.yaml right? (a project can run this itself)
  pod_values.py needs --app hook --from FILE       writes apps/hook/needs.yaml: what the app may have on AWS
  pod_values.py render --app hook --env staging    writes apps/hook/staging/values.yaml
  pod_values.py render --all                       the same for every app and environment that has a release.yaml
  pod_values.py render ... --check                 writes nothing, fails when a values.yaml is out of date

render reads pod.yaml, settings.yaml and release.yaml in apps/<app>/<env>/, and apps/<app>/needs.yaml.
It stops when pod.yaml asks for more than needs.yaml allows: an app must not be able to give itself rights.
It needs Python 3 and PyYAML. The formats are explained in scripts/README.md.
"""
import argparse
import difflib
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is missing. Install it with: python3 -m pip install pyyaml")

ENVIRONMENTS = ("staging", "production")
STAGING_HOST = "{app}-backend.staging.teamofsilicons.com"
HEADER = "# Made by scripts/pod_values.py. Never edit this file: change pod.yaml or settings.yaml and run the script again.\n"
DEFAULT_SIZE = {"cpu": "25m", "memory": "64Mi", "memory_limit": "256Mi", "tmp": "64Mi"}
DEFAULT_SCALE = {"min": 1, "max": 6, "cpu_percent": 70}
DEFAULT_WORKER_SCALE = {"min": 1, "max": 1, "cpu_percent": 70}
# Ports inside our own network for things in `needs.other`.
OTHER_PORTS = {"clickhouse": [8123, 8443, 9000, 9440], "redis": [], "package-checker": []}   # redis: the same way as valkey. package-checker: a rule of its own
# The limits for everybody, and the only apps that may go above one of them. A new exception is a decision of the infrastructure.
LIMITS = {"max_request_mb": 512, "stop_seconds": 660}
EXCEPTIONS = {("extend", "max_request_mb"): 1024, ("briefcase", "max_request_mb"): 5120}
CALLS_EXCEPTIONS = {("ring", "stop_seconds"): 18000}   # only for programs with `calls_server: true`: they end when the last call does
STOP_FIRST_SECONDS = 30                                # nothing answers while a program with `update: stop_first` stops
# Settings that the infrastructure fills in by itself.
FILLED_IN = {"TRUSTED_PROXY_NETWORKS", "PEERS_HOST", "POD_IP", "POD_NAME", "HOST_IP", "AWS_REGION", "AWS_EC2_METADATA_DISABLED"}
# The addresses of all our apps. The chart gives them to every pod, so nobody writes them a second time.
ADDRESS_FILE = Path(__file__).resolve().parent.parent / "chart/backend/files/addresses.yaml"
ADDRESS = re.compile(r"^SILICON_[A-Z0-9_]+_URL$")
OUR_DOMAIN = ".teamofsilicons.com"
OLD_NAMES = {"ACCOUNTS_BACKEND_URL": "SILICON_ACCOUNTS_BACKEND_URL", "ACCOUNTS_URL": "SILICON_ACCOUNTS_BACKEND_URL"}
RESERVED = {"server", "migrate", "watch", "peers", "public", "practice", "certificate", "settings", "secrets", "reachable", "closed", "out"}
AWS_ACTION = re.compile(r"^[a-z0-9-]+:[A-Za-z0-9]+\*?$")
DB_USER = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
MAX_NAME = 52  # Kubernetes allows no more for a timed job

SETTING = re.compile(r"^[A-Z][A-Z0-9_]*$")
NAME = re.compile(r"^[a-z]([a-z0-9-]*[a-z0-9])?$")
HOST = re.compile(r"^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$")
CPU = re.compile(r"^(\d+m|\d+(\.\d+)?)$")
MEMORY = re.compile(r"^(\d+)(Ki|Mi|Gi)$")
# Things that must never be in this repository. Only the kind is shown, never the value. An account number stands alone: 12 digits in the
# middle of a commit or a fingerprint are no account number (3 of 100 fingerprints have them).
PRIVATE = [
    ("an AWS account number", re.compile(r"(?<![0-9A-Za-z])(?!0{12})\d{12}(?![0-9A-Za-z])")),
    ("an AWS access key", re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")),
    ("an address with a password in it", re.compile(r"://[^/\s:@]*:[^/\s@]+@")),
    ("a sign-in token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|sk[-_](live|ant|proj)[-_][A-Za-z0-9_-]{10,}|eyJ[A-Za-z0-9_-]{20,}\.)")),
]


class Loader(yaml.SafeLoader):
    """Like the normal one, but the same key twice is an error instead of the last one winning silently."""


class TextLoader(yaml.BaseLoader):
    """The same, and every value stays the text people wrote: yes, 1.10 and 007 are not changed."""


def _mapping(loader, node):
    result = {}
    for key, value in node.value:
        name = loader.construct_object(key, deep=True)
        if not isinstance(name, (str, int, float, bool)) or name in result:
            raise yaml.constructor.ConstructorError(None, None, f"`{key.value}` is there twice", key.start_mark)
        result[name] = loader.construct_object(value, deep=True)
    return result


for _loader in (Loader, TextLoader):
    _loader.add_constructor("tag:yaml.org,2002:map", _mapping)


class Problems:
    """Collects everything that is wrong, so that people see all of it at once."""

    def __init__(self, file):
        self.file, self.errors, self.warnings = file, [], []

    def error(self, where, text):
        self.errors.append(f"{self.file}: {where}: {text}" if where else f"{self.file}: {text}")

    def warn(self, where, text):
        self.warnings.append(f"{self.file}: note: {where}: {text}")


def load(path, loader=Loader):
    try:
        data = yaml.load(Path(path).read_text(encoding="utf-8"), Loader=loader)
    except FileNotFoundError:
        raise SystemExit(f"{path}: this file is missing")
    except (yaml.YAMLError, UnicodeDecodeError) as problem:
        mark = getattr(problem, "problem_mark", None)
        line = f" (line {mark.line + 1})" if mark else ""
        raise SystemExit(f"{path}: this isn't valid YAML{line}: {getattr(problem, 'problem', None) or problem}")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: must be a list of `name: value` lines")
    return data


ADDRESSES = load(ADDRESS_FILE)


# ---------------------------------------------------------------- small checks

def known(p, where, data, allowed, required=()):
    """Is it a mapping with only known keys? Returns it, or an empty one."""
    if not isinstance(data, dict):
        p.error(where, "must be `name: value` lines")
        return {}
    for key in data:
        if key not in allowed:
            near = difflib.get_close_matches(str(key), list(allowed), 1)
            hint = f"Did you mean `{near[0]}`?" if near else "Known are: " + ", ".join(allowed)
            p.error(where, f"I don't know `{key}`. {hint}")
    for key in required:
        if data.get(key) in (None, "", []):
            p.error(where, f"`{key}` is missing")
    return data


def whole(p, where, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        p.error(where, f"must be a whole number from {low} to {high}, not `{value}`")
        return False
    return True


def yes_no(p, where, data, key, default):
    value = data.get(key, default)
    if not isinstance(value, bool):
        p.error(where, f"`{key}` must be true or false, not `{value}`")
        return default
    return value


def ports(p, where, value):
    """Numbers, or ranges such as "7882-7892". Returns every single port."""
    result = []
    for item in items(p, where, value):
        match = re.match(r"^(\d+)(?:-(\d+))?$", str(item))
        first, last = (int(match[1]), int(match[2] or match[1])) if match else (0, 0)
        if not 1024 <= first <= last <= 65535 or 8080 in range(first, last + 1):
            p.error(where, f'`{item}` must be a port from 1024 to 65535, but not 8080, or a range like "7882-7892"')
        else:
            result += range(first, last + 1)
    if len(result) > 50:
        p.error(where, f"{len(result)} ports are too many, 50 is the most")
        result = []
    return sorted(set(result))


def items(p, where, value):
    if value is None:
        return []
    if not isinstance(value, list):
        p.error(where, "must be a list, for example [ONE, TWO]")
        return []
    return value


def names(p, where, value, pattern=SETTING, example="CAPITALS_AND_UNDERSCORES"):
    good = []
    for name in items(p, where, value):
        if not isinstance(name, str) or not pattern.match(name):
            p.error(where, f"`{name}` isn't a usable name. Write it like {example}")
        elif name in good:
            p.error(where, f"`{name}` is there twice")
        else:
            good.append(name)
    return good


def meanings(p, where, value):
    """The names in an `env` part."""
    if value is not None and not isinstance(value, dict):
        p.error(where, "must be `NAME: what it means` lines")
        return []
    good = names(p, where, list(value or {}))
    for name in good:
        if ADDRESS.match(name) and name not in ADDRESSES:
            near = difflib.get_close_matches(name, ADDRESSES, 1)
            p.error(where, f"`{name}` isn't in the shared list of our addresses (chart/backend/files/addresses.yaml)." + (f" Did you mean `{near[0]}`?" if near else "")
                    + " For an address of somebody else take a name that doesn't start with SILICON_")
    return good


def no_address(p, where, given):
    for name in given:
        if ADDRESS.match(str(name)):
            p.error(where, f"`{name}` is an address, not a secret. List it in `env`; its value comes from the shared list of our addresses")


def command(p, where, value):
    if not isinstance(value, list) or not value or not all(isinstance(part, str) and part for part in value):
        p.error(where, 'must be a list of texts, for example ["/server", "serve"]')
        return []
    return value


def megabytes(text):
    match = MEMORY.match(str(text))
    return int(match[1]) * {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024}[match[2]] if match else None


def check_size(p, where, data, defaults, partial=False):
    data = known(p, where, data or {}, list(DEFAULT_SIZE))
    size = {**defaults, **data}
    if not CPU.match(str(size["cpu"])) or str(size["cpu"]) in ("0", "0m"):
        p.error(where, f"cpu `{size['cpu']}`: write it like 100m (a tenth of a core) or 1")
    for key in ("memory", "memory_limit", "tmp"):
        if not megabytes(size[key]):
            p.error(where, f"{key} `{size[key]}`: write it like 128Mi or 1Gi")
    if "memory" in data and "memory_limit" not in data and not partial:
        if (megabytes(size["memory"]) or 0) > (megabytes(size["memory_limit"]) or 0):
            size["memory_limit"] = size["memory"]
    if (megabytes(size["memory"]) or 0) > (megabytes(size["memory_limit"]) or 0):
        p.error(where, f"memory ({size['memory']}) is more than memory_limit ({size['memory_limit']})")
    return {key: str(size[key]) for key in DEFAULT_SIZE}


def check_scale(p, where, data, defaults):
    data = known(p, where, data or {}, list(DEFAULT_SCALE))
    scale = {**defaults, **data}
    if "min" in data and "max" not in data and isinstance(data["min"], int):
        scale["max"] = max(scale["max"], data["min"])
    good = whole(p, f"{where}.min", scale["min"], 0, 100) and whole(p, f"{where}.max", scale["max"], 1, 100)
    whole(p, f"{where}.cpu_percent", scale["cpu_percent"], 10, 95)
    if good and scale["min"] < 1:
        p.error(f"{where}.min", "must be at least 1")
    elif good and scale["min"] > scale["max"]:
        p.error(where, f"min ({scale['min']}) is more than max ({scale['max']})")
    return {key: scale[key] for key in DEFAULT_SCALE}


def limit_of(app, key, calls=False):
    return CALLS_EXCEPTIONS.get((app, key)) if calls and (app, key) in CALLS_EXCEPTIONS else EXCEPTIONS.get((app, key), LIMITS[key])


def check_update(p, where, data, defaults, calls, stop_seconds):
    """How a program is updated. Returns (start_first or stop_first, its default scale)."""
    update = data.get("update", "start_first")
    if update not in ("start_first", "stop_first"):
        p.error(where, f"`update` must be start_first or stop_first, not `{update}`")
    if update != "stop_first":
        return "start_first", defaults
    if calls:
        p.error(where, "`update: stop_first` would end every running call. A program with `calls_server` must start first")
    if isinstance(stop_seconds, int) and stop_seconds > STOP_FIRST_SECONDS:
        p.error(where, f"with `update: stop_first` nothing answers until the old copy has ended, so `stop_seconds` can be {STOP_FIRST_SECONDS} at most, not {stop_seconds}")
    return "stop_first", {**defaults, "max": 1}


def one_copy(p, where, update, scale):
    if update == "stop_first" and isinstance(scale["max"], int) and scale["max"] > 1:
        p.error(where, f"with `update: stop_first` two copies must never run at the same time, so max must be 1, not {scale['max']}")


def check_path(p, where, data, pod, seen):
    """A path of the app's address that a worker answers instead of the server."""
    data = known(p, where, data, ["path", "worker", "port"], required=["path", "worker", "port"])
    path, name, port = data.get("path"), data.get("worker"), data.get("port")
    if path and (not re.match(r"^(/[A-Za-z0-9_-]+)+$", str(path)) or path in seen):
        p.error(where, f"path `{path}` must be there once and look like /rtc")
    seen.add(path)
    worker = next((w for w in pod["workers"] if w["name"] == name), None)
    if name and not worker:
        p.error(where, f"there is no worker `{name}`")
    elif worker and port and port not in worker["inner_ports"]:
        p.error(where, f"port {port} must be in the `inner_ports` of the worker `{name}`")
    return {"path": path, "worker": name, "port": port}


CRON = [("minute", 0, 59, ""), ("hour", 0, 23, ""), ("day", 1, 31, ""),
        ("month", 1, 12, "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC"), ("weekday", 0, 7, "SUN MON TUE WED THU FRI SAT")]


def check_schedule(p, where, value):
    parts = value.split() if isinstance(value, str) else []
    if len(parts) != 5:
        p.error(where, f'schedule `{value}`: five parts in quotes: minute hour day month weekday, for example "15 3 * * *" (03:15 UTC)')
        return
    for part, (label, low, high, words) in zip(parts, CRON):
        for piece in part.upper().split(","):
            for i, word in enumerate(words.split()):
                piece = piece.replace(word, str(i + low))
            match = re.match(r"^(\*|(\d+)(-(\d+))?)(/(\d+))?$", piece)
            numbers = [int(n) for n in (match[2], match[4]) if n] if match else []
            if not match or any(not low <= n <= high for n in numbers) or numbers != sorted(numbers) or match[6] and int(match[6]) == 0:
                p.error(where, f"schedule `{value}`: the {label} `{part}` must be {low} to {high}, *, or like */5")
                break


# ---------------------------------------------------------------- pod.yaml

POD_KEYS = ["name", "group", "host", "serve", "migrate", "port", "needs", "env", "secrets", "migrate_secrets", "calls", "size", "scale",
            "live_connections", "workers", "jobs", "optional", "data_today", "max_request_mb", "max_request_seconds", "stop_seconds",
            "peers", "calls_server", "practice_stand_ins", "update", "inner_ports", "public_ports", "paths", "signed_in_path", "also_hosts"]
WORKER_KEYS = ["name", "command", "size", "scale", "health", "dockerfile", "reachable", "secrets", "internet", "calls_server", "env",
               "update", "stop_seconds", "inner_ports", "public_ports"]


def check_pod(data, file="pod.yaml"):
    """Checks a pod.yaml. Returns it in one fixed form, with all defaults filled in, and the problems."""
    p = Problems(file)
    known(p, "", data, POD_KEYS, required=["name", "group", "host", "serve"])
    pod = {"name": data.get("name"), "group": data.get("group"), "host": data.get("host")}

    if pod["name"] and (not isinstance(pod["name"], str) or not NAME.match(pod["name"]) or len(pod["name"]) > 30):
        p.error("name", f"`{pod['name']}`: lower case letters, digits and -, starting with a letter, at most 30 characters")
    if pod["group"] and pod["group"] not in ("core", "app"):
        p.error("group", f"must be core or app, not `{pod['group']}`")
    if pod["host"] and not HOST.match(str(pod["host"])):
        p.error("host", f"`{pod['host']}`: only the name, without https:// and without a path, for example backend.hook.teamofsilicons.com")
    pod["also_hosts"] = names(p, "also_hosts", data.get("also_hosts"), HOST, "api.hook.teamofsilicons.com")   # older names of the same server
    if len(pod["also_hosts"]) > 9:
        p.error("also_hosts", f"{len(pod['also_hosts'])} names are too many, 9 is the most")
    for name in pod["also_hosts"]:
        if not name.endswith(OUR_DOMAIN):
            p.error("also_hosts", f"`{name}` must end in {OUR_DOMAIN}")
        elif name == pod["host"]:
            p.error("also_hosts", f"`{name}` is already the `host`")
        elif any(address == f"https://{name}" for key, address in ADDRESSES.items() if key.endswith("_BACKEND_URL")):
            p.error("also_hosts", f"`{name}` is the address of another backend")
    if data.get("port", 8080) != 8080:
        p.error("port", "every backend answers on port 8080")
    pod["serve"] = command(p, "serve", data["serve"]) if data.get("serve") else []
    pod["migrate"] = command(p, "migrate", data["migrate"]) if data.get("migrate") else []

    # settings and secrets
    pod["env"] = meanings(p, "env", data.get("env"))
    pod["secrets"] = names(p, "secrets", data.get("secrets"))
    pod["migrate_secrets"] = names(p, "migrate_secrets", data.get("migrate_secrets"))
    no_address(p, "secrets", pod["secrets"])
    no_address(p, "migrate_secrets", pod["migrate_secrets"])
    for a, b in (("env", "secrets"), ("env", "migrate_secrets")):   # a name may be in secrets and in migrate_secrets
        for name in pod[a]:
            if name in pod[b]:
                p.error(b, f"`{name}` is also in {a}. It can only be in one of them")
    for name, new in OLD_NAMES.items():
        workers = [w.get("env") for w in data.get("workers") or [] if isinstance(w, dict)]
        if name in pod["env"] + pod["secrets"] or any(isinstance(env, dict) and name in env for env in workers):
            p.error("env", f"`{name}` is the old name. Use `{new}`")
    if pod["migrate_secrets"] and not pod["migrate"]:
        p.error("migrate_secrets", "there is no `migrate` command that could use them")

    # needs
    needs = known(p, "needs", data.get("needs") or {}, ["postgres", "files", "valkey", "other", "postgres_users", "aws", "tcp", "udp", "certificate"])
    pod["postgres"] = yes_no(p, "needs", needs, "postgres", False)
    pod["valkey"] = yes_no(p, "needs", needs, "valkey", False)
    users = names(p, "needs.postgres_users", needs.get("postgres_users"), DB_USER, "worker")
    if users and not pod["postgres"]:
        p.error("needs.postgres_users", "`postgres` must be true for that")
    pod["postgres_users"] = [full_user(pod["name"], user) for user in users]
    for user in pod["postgres_users"]:
        if user == database_of(pod["name"]) or pod["postgres_users"].count(user) > 1:
            p.error("needs.postgres_users", f"`{user}` is there twice. The user called like the app is always there, except when you name a migrator")
    pod["buckets"] = []
    for i, bucket in enumerate(items(p, "needs.files", needs.get("files"))):
        where = f"needs.files[{i + 1}]"
        if isinstance(bucket, dict) and len(bucket) == 1 and "name" not in bucket:
            bucket = dict(zip(("name", "holds"), next(iter(bucket.items()))))
        bucket = known(p, where, bucket, ["name", "holds", "env", "browser"], required=["name", "holds"])
        browser = yes_no(p, where, bucket, "browser", False)
        name, setting = bucket.get("name"), bucket.get("env")
        if name and (not isinstance(name, str) or not NAME.match(name) or len(name) > 20):
            p.error(where, f"name `{name}`: lower case letters, digits and -, at most 20 characters")
        if name in [b["name"] for b in pod["buckets"]]:
            p.error(where, f"name `{name}` is there twice")
        if setting is None:
            p.warn(where, "without `env` the server isn't told the bucket's name. Add the setting it reads, for example env: HOOK_UPLOADS_BUCKET")
        elif not SETTING.match(str(setting)):
            p.error(where, f"env `{setting}`: write it like HOOK_UPLOADS_BUCKET")
        elif setting in pod["secrets"]:
            p.error(where, f"env `{setting}` is also in secrets. A bucket's name is not a secret")
        pod["buckets"].append({"name": name, "holds": str(bucket.get("holds")), "browser": browser, "env": setting})
    pod["other"] = names(p, "needs.other", needs.get("other"), re.compile(r"^[a-z][a-z0-9-]*$"), "clickhouse")
    for name in pod["other"]:
        if name not in OTHER_PORTS:
            p.warn("needs.other", f"the network rules don't know `{name}`. If it is inside our own network, tell the infrastructure project its port")
    pod["aws"] = names(p, "needs.aws", needs.get("aws"), AWS_ACTION, "lambda:InvokeFunction")
    pod["tcp"], pod["udp"] = ports(p, "needs.tcp", needs.get("tcp")), ports(p, "needs.udp", needs.get("udp"))
    pod["certificate"] = needs.get("certificate") or ""
    if pod["certificate"] and not HOST.match(str(pod["certificate"])):
        p.error("needs.certificate", f"`{pod['certificate']}` must be one name, for example quic.stream.teamofsilicons.com")
    elif pod["certificate"] and len(pod["udp"]) != 1:
        p.error("needs.certificate", "goes with exactly one port in needs.udp. Callers reach it on port 443, the port of QUIC")
    peers = known(p, "peers", data.get("peers") or {}, ["tcp", "udp"])
    pod["peers"] = {"tcp": [], "udp": []}
    for kind in ("tcp", "udp"):
        for port in items(p, f"peers.{kind}", peers.get(kind)):
            if whole(p, f"peers.{kind}", port, 1024, 65535):
                pod["peers"][kind].append(port)

    # size, scale and updates
    pod["calls_server"] = yes_no(p, "calls_server", data, "calls_server", False)
    pod["stop_seconds"] = data.get("stop_seconds", 30)
    good_stop = whole(p, "stop_seconds", pod["stop_seconds"], 5, limit_of(pod["name"], "stop_seconds", pod["calls_server"]))
    pod["size"] = check_size(p, "size", data.get("size"), DEFAULT_SIZE)
    pod["update"], defaults = check_update(p, "update", data, DEFAULT_SCALE, pod["calls_server"], pod["stop_seconds"])
    pod["scale"] = check_scale(p, "scale", data.get("scale"), defaults)
    one_copy(p, "scale", pod["update"], pod["scale"])
    pod["inner_ports"] = ports(p, "inner_ports", data.get("inner_ports"))

    # workers and jobs
    used = set()

    def part_name(where, name):
        if not isinstance(name, str) or not NAME.match(name):
            p.error(where, f"name `{name}`: lower case letters, digits and -, starting with a letter")
        elif name in RESERVED:
            p.error(where, f"the name `{name}` is already used by the infrastructure. Take another one")
        elif name in used:
            p.error(where, f"the name `{name}` is there twice (workers and jobs share their names)")
        elif len(f"{pod['name']}-{name}") > MAX_NAME:
            p.error(where, f"`{pod['name']}-{name}` is longer than {MAX_NAME} characters")
        used.add(name)

    pod["workers"] = []
    for i, worker in enumerate(items(p, "workers", data.get("workers"))):
        where = f"workers[{i + 1}]"
        worker = known(p, where, worker, WORKER_KEYS, required=["name", "command"])
        if worker.get("name"):
            where = f"worker {worker['name']}"
            part_name(where, worker["name"])
        calls, stop_seconds = yes_no(p, where, worker, "calls_server", False), worker.get("stop_seconds", pod["stop_seconds"])
        if "stop_seconds" in worker:
            whole(p, f"{where}: stop_seconds", stop_seconds, 5, limit_of(pod["name"], "stop_seconds", calls))
        update, defaults = check_update(p, where, worker, DEFAULT_WORKER_SCALE, calls, stop_seconds)
        result = {
            "name": worker.get("name"),
            "command": command(p, f"{where}: command", worker["command"]) if worker.get("command") else [],
            "size": check_size(p, f"{where}: size", worker.get("size"), DEFAULT_SIZE),
            "scale": check_scale(p, f"{where}: scale", worker.get("scale"), defaults),
            "update": update, "stop_seconds": stop_seconds,
            "health": "port" if worker.get("health") == "port" else yes_no(p, where, worker, "health", False),
            "inner_ports": ports(p, f"{where}: inner_ports", worker.get("inner_ports")),
            "public_ports": yes_no(p, where, worker, "public_ports", False),
            "reachable": yes_no(p, where, worker, "reachable", False),
            "internet": yes_no(p, where, worker, "internet", True),
            "calls_server": calls,
            "own_image": bool(worker.get("dockerfile")),
            "env": meanings(p, f"{where}: env", worker.get("env")),      # besides the shared ones
            "secrets": worker_secrets(p, where, worker, pod),
        }
        one_copy(p, f"{where}: scale", update, result["scale"])
        if result["health"] == "port" and not result["inner_ports"]:
            p.error(where, "`health: port` checks whether the first of `inner_ports` is open, so list one there")
        for name in result["env"]:
            if name in result["secrets"]:
                p.error(where, f"`{name}` is in its env and in its secrets. It can only be in one of them")
        if "dockerfile" in worker and (not isinstance(worker["dockerfile"], str) or not worker["dockerfile"]
                                       or worker["dockerfile"].startswith("/") or ".." in worker["dockerfile"].split("/")):
            p.error(where, "`dockerfile` must be a path from the project's root folder, for example renderer/Dockerfile")
        if result["reachable"] and result["health"] is not True:
            p.warn(where, "it is reachable but has `health: false`, so a copy gets requests before it is ready, and some fail during an update")
        pod["workers"].append(result)

    pod["jobs"] = []
    for i, job in enumerate(items(p, "jobs", data.get("jobs"))):
        where = f"jobs[{i + 1}]"
        job = known(p, where, job, ["name", "schedule", "command", "max_minutes"], required=["name", "schedule", "command", "max_minutes"])
        if job.get("name"):
            where = f"job {job['name']}"
            part_name(where, job["name"])
        if job.get("schedule"):
            check_schedule(p, where, job["schedule"])
        if job.get("max_minutes") is not None:
            whole(p, f"{where}: max_minutes", job["max_minutes"], 1, 1440)
        pod["jobs"].append({"name": job.get("name"), "command": command(p, f"{where}: command", job["command"]) if job.get("command") else [],
                            "schedule": job.get("schedule"), "max_minutes": job.get("max_minutes"), "size": pod["size"], "suspend": False})

    calls = [w["name"] for w in pod["workers"] if w["calls_server"]] + (["server"] if pod["calls_server"] else [])
    public = [w["name"] for w in pod["workers"] if w["public_ports"]] + (["server"] if yes_no(p, "public_ports", data, "public_ports", False) else [])
    if calls and not pod["tcp"] + pod["udp"]:
        p.error("calls_server", "is only for programs with ports of their own. List them in needs.tcp and needs.udp")
    if len(calls) > 1 and len(public) != 1:
        p.error("calls_server", f"{' and '.join(calls)} run on the servers for calls. Exactly one of them needs `public_ports: true` and gets needs.tcp and needs.udp")
    for name in public:
        if name not in calls:
            p.error("public_ports", f"`{name}` needs `calls_server: true` for that")
    pod["ports_of"] = (public or calls or ["server"])[0]
    for name, inner in [("server", pod["inner_ports"])] + [(w["name"], w["inner_ports"]) for w in pod["workers"]]:
        if pod["ports_of"] == name and set(inner) & set(pod["tcp"]):
            p.error("inner_ports", f"{sorted(set(inner) & set(pod['tcp']))} of `{name}` are also in needs.tcp, so everybody could reach them")
    seen = set()
    pod["paths"] = [check_path(p, f"paths[{i + 1}]", path, pod, seen) for i, path in enumerate(items(p, "paths", data.get("paths")))]

    # the rest
    pod["optional"] = names(p, "optional", data.get("optional"))
    stored = {s for w in pod["workers"] for s in w["secrets"].values()} | set(pod["secrets"])
    worker_env = {name for w in pod["workers"] for name in w["env"]}
    for name in pod["optional"]:
        if name not in pod["env"] and name not in worker_env and name not in stored and name not in pod["migrate_secrets"]:
            p.error("optional", f"`{name}` is neither in env nor in secrets")
    pod["stored"] = sorted(stored)
    pod["stand_ins"] = names(p, "practice_stand_ins", data.get("practice_stand_ins"))
    read = set(pod["env"]) | worker_env | stored | set(pod["migrate_secrets"]) | {name for w in pod["workers"] for name in w["secrets"]}
    for name in pod["stand_ins"]:
        if name not in read and name not in ADDRESSES:
            p.error("practice_stand_ins", f"`{name}` is neither in env nor in secrets")
    pod["signed_in_path"] = data.get("signed_in_path") or ""   # answers 401 without a sign-in. The job that watches a release asks it
    if pod["signed_in_path"] and not re.match(r"^/[A-Za-z0-9/._~-]*$", str(pod["signed_in_path"])):
        p.error("signed_in_path", f"`{pod['signed_in_path']}` must be a path like /v1/me")
    names(p, "calls", data.get("calls"), NAME, "accounts")
    pod["live"] = yes_no(p, "live_connections", data, "live_connections", False)
    if "data_today" in data and (not isinstance(data["data_today"], str) or len(data["data_today"]) > 200):
        p.error("data_today", "must be a short text, for example sqlite, files, postgres on the server, or rds")
    if "max_request_mb" in data:
        whole(p, "max_request_mb", data["max_request_mb"], 1, limit_of(pod["name"], "max_request_mb"))
    pod["request_seconds"] = data.get("max_request_seconds", 30)
    if whole(p, "max_request_seconds", pod["request_seconds"], 1, 900) and good_stop:
        if pod["request_seconds"] > pod["stop_seconds"]:
            p.warn("max_request_seconds", f"requests may take {pod['request_seconds']} seconds, but a stopping copy ends after {pod['stop_seconds']}. "
                   "Longer requests are cut off at every update")
    return pod, p


def database_of(app):
    """The name of an app's database. A user with this name owns it, if the app names no migrator."""
    return str(app).replace("-", "_")


def owner_of(app, users=()):
    """The owner of an app's database runs `migrate`: only the owner may make tables. `users` is `postgres_users`."""
    migrator = f"{database_of(app)}_migrator"
    return migrator if migrator in [full_user(app, str(user)) for user in users or ()] else database_of(app)


def full_user(app, user):
    """A short name belongs to the app. A name with _ in it is used as written, because some SQL names its users."""
    return user if "_" in user else f"{database_of(app)}_{user}"


def worker_secrets(p, where, worker, pod):
    """Which secrets a worker gets: {name the program reads: name of the stored secret}. If the key is there, only these."""
    shared = {name: name for name in pod["secrets"]}
    given = worker.get("secrets")
    if "secrets" not in worker or given is None:
        return shared                                         # left out: the same as the server
    if isinstance(given, dict):                               # name the program reads: name of the stored secret
        no_address(p, f"{where}: secrets", sorted({str(n) for pair in given.items() for n in pair}))
        for name, stored in given.items():
            for text in (name, stored):
                if not SETTING.match(str(text)):
                    p.error(where, f"secrets: `{text}` isn't a usable name. Write it like CAPITALS_AND_UNDERSCORES")
            if name in pod["env"]:
                p.error(where, f"secrets: `{name}` is also in env. It can only be in one of them")
            if stored in pod["migrate_secrets"] and stored not in pod["secrets"]:
                p.error(where, f"secrets: `{stored}` is only for the migrate command")
        return dict(sorted((str(name), str(stored)) for name, stored in given.items()))
    wanted = names(p, f"{where}: secrets", given)             # a list: only these. An empty one: none
    for name in wanted:
        if name not in pod["secrets"]:
            p.error(where, f"secrets: `{name}` isn't in the `secrets` list of this file. If only this worker gets it, write `{name}: {name}`")
    return {name: name for name in sorted(wanted)}


# ---------------------------------------------------------------- needs.yaml: what an app may have on AWS

NEEDS_KEYS = ["name", "group", "host", "postgres", "postgres_users", "files", "aws", "valkey", "other", "tcp", "udp", "certificate",
              "calls_server", "secrets", "migrate_secrets", "images", "also_hosts"]
NEEDS_HEADER = """# What this app may have on AWS. Terraform reads this file and nothing else of the app.
# Made by: scripts/pod_values.py needs --app {app} --from POD_YAML
# A person looks at every change here, because the app itself must not be able to give itself rights.
"""


def needs_of(pod):
    """What one pod.yaml asks for."""
    return {
        "name": pod["name"], "group": pod["group"], "host": pod["host"],
        "postgres": pod["postgres"], "postgres_users": sorted(pod["postgres_users"]),
        "files": [{"name": b["name"], "holds": b["holds"], "browser": b["browser"]} for b in sorted(pod["buckets"], key=lambda b: b["name"])],
        "aws": sorted(pod["aws"]), "valkey": pod["valkey"], "other": sorted(pod["other"]), "tcp": pod["tcp"], "udp": pod["udp"],
        "certificate": pod["certificate"], "calls_server": pod["calls_server"] or any(w["calls_server"] for w in pod["workers"]),
        "secrets": pod["stored"], "migrate_secrets": sorted(pod["migrate_secrets"]),
        "images": sorted(w["name"] for w in pod["workers"] if w["own_image"]), "also_hosts": sorted(pod["also_hosts"]),
    }


def check_needs(data, file):
    """Checks a needs.yaml. Every key must be there, so that nothing is allowed or forbidden by accident. Only also_hosts may be left out: none."""
    p = Problems(file)
    known(p, "", data, NEEDS_KEYS)
    for key in NEEDS_KEYS:
        if data.get(key) is None and key != "also_hosts":
            p.error("", f"`{key}` is missing")
    names(p, "also_hosts", data.get("also_hosts"), HOST, "api.hook.teamofsilicons.com")
    for key in ("postgres", "valkey", "calls_server"):
        yes_no(p, key, data, key, False)
    names(p, "postgres_users", data.get("postgres_users"), DB_USER, "hook_worker")
    names(p, "aws", data.get("aws"), AWS_ACTION, "lambda:InvokeFunction")
    names(p, "secrets", data.get("secrets"))
    names(p, "migrate_secrets", data.get("migrate_secrets"))
    names(p, "images", data.get("images"), NAME, "renderer")
    names(p, "other", data.get("other"), NAME, "clickhouse")
    ports(p, "tcp", data.get("tcp"))
    ports(p, "udp", data.get("udp"))
    for i, bucket in enumerate(items(p, "files", data.get("files"))):
        bucket = known(p, f"files[{i + 1}]", bucket, ["name", "holds", "browser"], required=["name"])
        yes_no(p, f"files[{i + 1}]", bucket, "browser", False)
    return p


def too_much(asked, allowed):
    """What `asked` has and `allowed` doesn't. Asking for less is fine."""
    result = []
    for key in ("name", "group", "host"):
        if asked[key] != allowed[key]:
            result.append(f"{key}: `{asked[key]}` instead of `{allowed[key]}`")
    for key in ("postgres", "valkey", "calls_server"):
        if asked[key] and not allowed[key]:
            result.append(key)
    if asked["certificate"] and asked["certificate"] != allowed["certificate"]:
        result.append(f"certificate: {asked['certificate']}")
    users = {full_user(allowed["name"], user) for user in allowed["postgres_users"]}
    result += [f"postgres_users: {user}" for user in asked["postgres_users"] if user not in users]
    buckets = {bucket["name"]: bucket for bucket in allowed["files"]}
    for bucket in asked["files"]:
        if bucket["name"] not in buckets:
            result.append(f"files: {bucket['name']}")
        elif bucket["browser"] and not buckets[bucket["name"]].get("browser", False):
            result.append(f"files: {bucket['name']} with browser: true")
    for key in ("aws", "other", "tcp", "udp", "secrets", "images"):
        result += [f"{key}: {item}" for item in asked[key] if item not in allowed[key]]
    result += [f"also_hosts: {name}" for name in asked["also_hosts"] if name not in (allowed.get("also_hosts") or [])]
    # A secret of the server may become one of the migrate command only. The other way round gives the server more.
    result += [f"migrate_secrets: {item}" for item in asked["migrate_secrets"] if item not in allowed["migrate_secrets"] + allowed["secrets"]]
    return result


def users_of_all(root, without=None):
    """{database user: app} of every needs.yaml, owners included."""
    found = {}
    for file in sorted(root.glob("apps/*/needs.yaml")):
        app = file.parent.name
        if app != without:
            data = load(file)
            for user in [database_of(app)] + [full_user(app, str(user)) for user in data.get("postgres_users") or []]:
                found.setdefault(user, app)
    return found


def doubled_users(p, root, app, users):
    others = users_of_all(root, without=app)
    for user in [database_of(app)] + [full_user(app, user) for user in users]:
        if user in others:
            p.error("postgres_users", f"the database user `{user}` already belongs to the app `{others[user]}`. Two apps must not share one")


def doubled_hosts(p, root, app, hosts):
    for file in sorted(root.glob("apps/*/needs.yaml")):
        other = load(file) if file.parent.name != app else {}
        for host in hosts:
            if host == other.get("host") or host in (other.get("also_hosts") or []):
                p.error("also_hosts", f"`{host}` already belongs to the app `{file.parent.name}`")


def merge_needs(all_needs):
    """Everything that any of them asks for: staging and production may run different versions."""
    result = dict(all_needs[0])
    for other in all_needs[1:]:
        for key in ("postgres", "valkey", "calls_server", "certificate"):
            result[key] = result[key] or other[key]
        for key in ("postgres_users", "aws", "other", "tcp", "udp", "secrets", "migrate_secrets", "images", "also_hosts"):
            result[key] = sorted(set(result[key]) | set(other[key]))
        buckets = {b["name"]: dict(b) for b in result["files"]}
        for bucket in other["files"]:
            old = buckets.setdefault(bucket["name"], dict(bucket))
            old["browser"] = old["browser"] or bucket["browser"]
        result["files"] = [buckets[name] for name in sorted(buckets)]
    return result


# ---------------------------------------------------------------- settings.yaml, release.yaml

def no_private(p, where, value):
    for kind, pattern in PRIVATE:
        if pattern.search(str(value)):
            p.error(where, f"this looks like {kind}. It must not be in this repository")


def check_image(p, where, data, repository):
    data = known(p, where, data or {}, ["repository", "digest"], required=["repository", "digest"])
    if data.get("repository") and data["repository"] != repository:
        p.error(where, f"repository must be `{repository}`, without the address of the image store")
    if data.get("digest") and not re.match(r"^sha256:[0-9a-f]{64}$", str(data["digest"])):
        p.error(where, "digest must be sha256: and 64 characters")
    return {"repository": data.get("repository"), "digest": data.get("digest")}


def ports_of(pod, part):
    mine = pod["ports_of"] == part
    return {"tcp": pod["tcp"] if mine else [], "udp": pod["udp"] if mine else []}


def build_values(pod, env, folder):
    """Puts the three files together. Returns the chart's input and the problems."""
    app = pod["name"]
    file = folder / "settings.yaml"
    p = Problems(file)
    raw = load(file)
    data = known(p, "", raw, ["env", "env_unlisted", "optional_secrets", "size", "scale", "workers", "jobs", "secrets_version", "public_load_balancer",
                          "cpu_request", "practice", "practice_ting", "practice_stand_ins", "paused", "from_store", "from_store_unlisted", "move_data", "own_valkey"])
    practice, practice_ting = yes_no(p, "practice", data, "practice", False), yes_no(p, "practice_ting", data, "practice_ting", False)
    if practice_ting and not practice:
        p.error("practice_ting", "goes only together with `practice: true`")
    store = f"/silicon/{'practice' if practice else env}/{app}"
    no_private(p, "", file.read_text(encoding="utf-8"))

    # settings: everything in pod.yaml must have a value here, except optional names and bucket names
    raw_text = load(file, TextLoader)
    from_buckets = {b["env"] for b in pod["buckets"] if b["env"]}
    secret_names = set(pod["stored"]) | set(pod["migrate_secrets"]) | {n for w in pod["workers"] for n in w["secrets"]}

    # Settings whose value is private (this repository is public), or must be exactly today's. They come from the Parameter Store like a secret.
    from_store = names(p, "from_store", data.get("from_store"))
    for name in from_store:
        if name not in pod["env"]:
            p.error("from_store", f"`{name}` isn't in the `env` list of pod.yaml")
        elif name in from_buckets | FILLED_IN | set(ADDRESSES):
            p.error("from_store", f"`{name}` is filled in by the infrastructure. Take it out")
        elif isinstance(raw_text.get("env"), dict) and name in raw_text["env"]:
            p.error("from_store", f"`{name}` also has a value under `env`. Only one of the two")
    # The same for names that the program reads but pod.yaml doesn't mention. A list of its own, so that a typing mistake above is still noticed.
    unlisted = names(p, "from_store_unlisted", data.get("from_store_unlisted"))
    for name in unlisted:
        if name in set(pod["env"]) | secret_names | from_buckets | FILLED_IN | set(ADDRESSES):
            p.error("from_store_unlisted", f"`{name}` is known already. Take it out")
    from_store += unlisted

    def values_for(where, text, expected):
        """The settings of one program: every expected name needs a value, and nothing else may be there."""
        if text is not None and not isinstance(text, dict):
            p.error(where, "must be `NAME: value` lines")
            return {}
        result = {}
        for name, value in (text or {}).items():
            if name in secret_names and name not in expected:
                p.error(where, f"`{name}` is a secret. Its value belongs in the AWS Parameter Store ({store}/{name}), never in this file")
            elif name in ADDRESSES:
                p.error(where, f"`{name}` comes from the shared list of our addresses (chart/backend/files/addresses.yaml). Take it out")
            elif name in FILLED_IN:
                p.error(where, f"`{name}` is filled in by the infrastructure. Take it out")
            elif name in from_buckets:
                p.error(where, f"`{name}` is a bucket's name and is filled in by itself. Take it out")
            elif name not in expected:
                near = difflib.get_close_matches(name, expected, 1)
                p.error(where, f"`{name}` isn't in the `env` list of pod.yaml." + (f" Did you mean `{near[0]}`?" if near else ""))
            elif not isinstance(value, str):
                p.error(where, f"`{name}` must be one text")
            elif value:
                result[name] = value
        for name in expected:
            if name not in result and name not in from_buckets | FILLED_IN | set(ADDRESSES) | set(from_store) and name not in pod["optional"]:
                p.error(where, f"`{name}` has no value for {env}. Add it here, or list it under `optional` in pod.yaml")
        return result

    settings = values_for("env", raw_text.get("env"), pod["env"])
    extra = raw_text.get("env_unlisted") or {}
    for name, value in extra.items() if isinstance(extra, dict) else [("env_unlisted", None)]:
        if not isinstance(value, str) or not SETTING.match(name):
            p.error("env_unlisted", "must be `NAME: value` lines")
        elif name in set(pod["env"]) | secret_names | from_buckets | FILLED_IN | set(ADDRESSES) | set(from_store):
            p.error("env_unlisted", f"`{name}` is known already. Take it out")
        else:
            settings[name] = value

    # optional secrets are used only when somebody says that they are filled in for this environment
    filled = names(p, "optional_secrets", data.get("optional_secrets"))
    all_stored = set(pod["stored"]) | set(pod["migrate_secrets"])
    for name in filled:
        if name not in pod["optional"] or name not in all_stored:
            p.error("optional_secrets", f"`{name}` isn't an optional secret in pod.yaml")
    absent = {n for n in pod["optional"] if n in all_stored and n not in filled}

    # Practice: these names get a harmless value from this file, instead of the real thing.
    raw_stand_ins = raw_text.get("practice_stand_ins") or {}
    stand_ins = {}
    for name, value in raw_stand_ins.items() if isinstance(raw_stand_ins, dict) else [("practice_stand_ins", None)]:
        if name not in pod["stand_ins"]:
            p.error("practice_stand_ins", f"`{name}` isn't in the `practice_stand_ins` list of pod.yaml")
        elif practice:
            stand_ins[name] = str(value)
    if practice and not practice_ting and "SILICON_TING_BACKEND_URL" in pod["stand_ins"]:
        stand_ins.setdefault("SILICON_TING_BACKEND_URL", "https://ting.invalid")     # the chart does the same for every other app
    for name in pod["stand_ins"] if practice else []:
        if not stand_ins.get(name):
            p.error("practice_stand_ins", f"`{name}` needs a harmless value for the practice copy")
    settings.update(stand_ins)
    absent |= set(stand_ins)
    from_store = [name for name in from_store if name not in stand_ins]

    def present(secrets, always=False):
        """What a program gets from the store. One that gets no secret (`secrets: []`) gets no private setting either."""
        found = {name: stored for name, stored in secrets.items() if stored not in absent and name not in stand_ins}
        return {**found, **{name: name for name in from_store}} if secrets or always else {}

    server = {"command": pod["serve"], "size": check_size(p, "size", data.get("size"), pod["size"], True),
              "scale": check_scale(p, "scale", data.get("scale"), pod["scale"]), "update": pod["update"], "secrets": present({n: n for n in sorted(pod["secrets"])}, always=True)}

    one_copy(p, "scale", pod["update"], server["scale"])

    # what one environment may change about workers and jobs
    def overrides(key, parts, allowed):
        given = data.get(key) or {}
        given = known(p, key, given, [part["name"] for part in parts]) if parts or given else {}
        return {name: known(p, f"{key}.{name}", value or {}, allowed) for name, value in given.items()}

    release_file = folder / "release.yaml"
    r = Problems(release_file)
    release = known(r, "", load(release_file, TextLoader), ["image", "images", "commit", "released_at", "repo", "back"], required=["image", "commit"])
    no_private(r, "", release_file.read_text(encoding="utf-8"))
    image = check_image(r, "image", release.get("image"), f"silicon/{app}")
    if release.get("commit") and not re.match(r"^[0-9a-f]{40}$", str(release["commit"])):
        r.error("commit", "must be the full commit, 40 characters")
    # These two are for the deploy workflow and Argo CD. They change nothing in the cluster.
    if "released_at" in release and not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", str(release["released_at"])):
        r.error("released_at", 'must look like "2026-12-26T01:02:03Z"')
    if "repo" in release and not re.match(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$", str(release["repo"])):
        r.error("repo", 'must look like "teamofsilicons/silicon-hook"')
    # Going back to an older version must not run its migrate: an old migrator refuses a database that a newer version changed.
    if release.get("back", "false") not in ("true", "false"):
        r.error("back", f"must be true or false, not `{release['back']}`")
    back = release.get("back") == "true"
    own = [w["name"] for w in pod["workers"] if w["own_image"]]
    images = known(r, "images", release.get("images") or {}, own) if own or release.get("images") else {}
    for name in own:
        if name not in images:
            r.error("images", f"the image of the worker `{name}` is missing, because it has its own `dockerfile`")

    workers, changes = [], overrides("workers", pod["workers"], ["size", "scale", "env"])
    texts = raw_text.get("workers") if isinstance(raw_text.get("workers"), dict) else {}
    for worker in pod["workers"]:
        change = changes.get(worker["name"], {})
        result = {key: worker[key] for key in ("name", "command", "health", "reachable", "internet")}
        result["innerPorts"] = worker["inner_ports"]
        result["size"] = check_size(p, f"workers.{worker['name']}.size", change.get("size"), worker["size"], True)
        result["scale"] = check_scale(p, f"workers.{worker['name']}.scale", change.get("scale"), worker["scale"])
        one_copy(p, f"workers.{worker['name']}.scale", worker["update"], result["scale"])
        result["update"], result["stopSeconds"] = worker["update"], worker["stop_seconds"]
        text = texts.get(worker["name"])
        own_env = values_for(f"workers.{worker['name']}.env", text.get("env") if isinstance(text, dict) else None, worker["env"])
        result["settings"] = dict(sorted({**own_env, **{name: stand_ins[name] for name in worker["env"] if name in stand_ins}}.items()))
        result["secrets"] = present(worker["secrets"])
        if worker["name"] in images and worker["own_image"]:
            result["image"] = check_image(r, f"images.{worker['name']}", images[worker["name"]], f"silicon/{app}-{worker['name']}")
        result["ports"] = ports_of(pod, worker["name"])
        result["callsServer"] = worker["calls_server"]
        workers.append(result)
    server.update(ports=ports_of(pod, "server"), callsServer=pod["calls_server"], innerPorts=pod["inner_ports"])
    if data.get("cpu_request") is not None and not CPU.match(str(data["cpu_request"])):
        p.error("cpu_request", f"`{data['cpu_request']}`: write it like 100m (a tenth of a processor) or 1")
    jobs, changes = [], overrides("jobs", pod["jobs"], ["size", "schedule", "suspend"])
    for job in pod["jobs"]:
        change = changes.get(job["name"], {})
        if "schedule" in change:
            check_schedule(p, f"jobs.{job['name']}", change["schedule"])
        jobs.append({**job, "schedule": change.get("schedule", job["schedule"]), "suspend": yes_no(p, f"jobs.{job['name']}", change, "suspend", False),
                     "size": check_size(p, f"jobs.{job['name']}.size", change.get("size"), server["size"], True)})

    # A small Valkey in the cluster instead of one from AWS.
    own_valkey = yes_no(p, "own_valkey", data, "own_valkey", False)
    if own_valkey and not pod["valkey"]:
        p.error("own_valkey", "goes only together with `valkey: true` in pod.yaml")

    # On the day the app moves: its own program for the old server's files. Only while it is paused.
    move, only_now, wish = {}, [], data.get("move_data")
    if wish is not None:
        wish = known(p, "move_data", wish, ["commands", "env", "secrets", "from_store", "before_migrate", "size", "room"], required=["commands"])
        if data.get("paused") is not True:
            p.error("move_data", "goes only together with `paused: true`")
        text = raw_text["move_data"] if isinstance(raw_text.get("move_data"), dict) else {}
        own, more = text.get("env") or {}, wish.get("secrets") or {}
        if not isinstance(own, dict) or not all(SETTING.match(str(k)) and isinstance(v, str) for k, v in own.items()):
            p.error("move_data.env", "must be `NAME: value` lines")
        if not isinstance(more, dict) or not all(SETTING.match(str(k)) and v in pod["stored"] and v not in absent for k, v in more.items()):
            p.error("move_data.secrets", "must be `NAME: SECRET` lines, with secrets of the server from pod.yaml")
        if not MEMORY.match(str(wish.get("room", "2Gi"))):
            p.error("move_data.room", "write it like 2Gi")
        # Private settings that only this program reads, so pod.yaml doesn't name them.
        only_now = [n for n in names(p, "move_data.from_store", wish.get("from_store")) if n not in pod["stored"] and n not in from_store]
        move = {"commands": [command(p, "move_data.commands", c) for c in items(p, "move_data.commands", wish.get("commands"))], "settings": own, "secrets": {**more, **{n: n for n in only_now}},
                "beforeMigrate": yes_no(p, "move_data", wish, "before_migrate", False), "size": check_size(p, "move_data.size", wish.get("size"), server["size"], True),
                "room": str(wish.get("room", "2Gi"))}

    values = {
        "app": app, "environment": env, "group": pod["group"], "commit": release.get("commit"),
        "host": pod["host"] if env == "production" else STAGING_HOST.format(app=app),
        "alsoHosts": sorted(pod["also_hosts"]) if env == "production" else [],
        "practice": practice, "paused": yes_no(p, "paused", data, "paused", False), "image": image, "cpuRequest": str(data.get("cpu_request") or ""),
        **({"ownValkey": True} if own_valkey else {}),
        **({"practiceTing": True} if practice_ting else {}),
        "server": server, "migrate": {"command": [] if back else pod["migrate"]}, **({"moveData": move} if move else {}), "workers": workers, "jobs": jobs,
        "settings": dict(sorted(settings.items())), "buckets": [{"name": b["name"], "env": b["env"]} for b in pod["buckets"] if b["env"]],
        "secrets": {"path": store, "version": str(data.get("secrets_version", 1)),
                    "shared": [n for n in pod["stored"] if n not in absent] + sorted([*from_store, *only_now]),
                    "migrate": sorted((set(pod["migrate_secrets"]) - absent) | set(from_store if pod["migrate_secrets"] else []))},
        "privateAccess": {"postgres": pod["postgres"], "valkey": (pod["valkey"] or "redis" in pod["other"]) and not own_valkey,
                          "otherPorts": sorted({port for name in pod["other"] for port in OTHER_PORTS.get(name, [])}),
                          "packageChecker": "package-checker" in pod["other"]},
        "stop": {"seconds": pod["stop_seconds"]}, "maxRequestSeconds": pod["request_seconds"], "signedInPath": pod["signed_in_path"],
        "peers": pod["peers"], "certificate": pod["certificate"], "paths": pod["paths"],
        "publicPorts": {"enabled": yes_no(p, "public_load_balancer", data, "public_load_balancer", False)},
    }
    p.errors += r.errors
    return values, p


# ---------------------------------------------------------------- commands

class Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def text_of(values):
    return HEADER + yaml.dump(values, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=150)


def show(problems):
    for line in problems.warnings:
        print(line, file=sys.stderr)
    for line in problems.errors:
        print(line, file=sys.stderr)
    return not problems.errors


def read_pod(file):
    pod, problems = check_pod(load(file), file)
    no_private(problems, "", Path(file).read_text(encoding="utf-8"))
    return pod, problems


def run_check(files):
    good = True
    for file in files:
        _, problems = read_pod(file)
        if show(problems):
            print(f"{file}: OK")
        else:
            good = False
    return good


def run_needs(root, app, files):
    """Writes needs.yaml from one or more pod.yaml files."""
    target = root / "apps" / app / "needs.yaml"
    asked = []
    for file in files:
        pod, problems = read_pod(file)
        if pod["name"] and pod["name"] != app:
            problems.error("name", f"is `{pod['name']}`, not `{app}`")
        if not show(problems):
            return False
        asked.append(needs_of(pod))
    new = merge_needs(asked)
    p = Problems(target)
    for file, one in zip(files, asked):
        for text in too_much(one, new):       # only name, group and host can differ here
            p.error("", f"{file} doesn't fit the first file: {text}")
    # What runs now must stay allowed, or Terraform would take a bucket away from the version that still uses it.
    for env in ENVIRONMENTS:
        file = target.parent / env / "pod.yaml"
        if file.exists():
            pod, _ = read_pod(file)
            for text in too_much(needs_of(pod), new):
                p.error("", f"{env} runs a version that still needs {text}. Add: --from {file}")
    doubled_users(p, root, app, new["postgres_users"])
    doubled_hosts(p, root, app, new["also_hosts"])
    if not show(p):
        return False
    old = load(target) if target.exists() else {}
    for key in NEEDS_KEYS:
        if old.get(key) != new[key]:
            print(f"  {key}: {old.get(key, 'nothing')} -> {new[key]}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(NEEDS_HEADER.format(app=app) + yaml.dump(new, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=150), encoding="utf-8")
    print(f"{target}: written. Look at the changes above before you allow them")
    return True


def render_one(root, app, env, only_check):
    folder = root / "apps" / app
    pod, problems = read_pod(folder / env / "pod.yaml")
    if pod["name"] and pod["name"] != app:
        problems.error("name", f"is `{pod['name']}`, but the folder is called `{app}`")
    if not show(problems):
        return False
    file = folder / "needs.yaml"
    if not file.exists():
        print(f"{file}: this file is missing. A person writes it once: scripts/pod_values.py needs --app {app} --from {folder / env / 'pod.yaml'}", file=sys.stderr)
        return False
    allowed = load(file)
    problems = check_needs(allowed, file)
    if problems.errors:
        return show(problems)
    for text in too_much(needs_of(pod), allowed):
        problems.error("", f"pod.yaml in {env} asks for something that isn't allowed yet: {text}")
    doubled_users(problems, root, app, allowed["postgres_users"])
    doubled_hosts(problems, root, app, allowed.get("also_hosts") or [])
    if not show(problems):
        print(f"If this is wanted, a person runs `scripts/pod_values.py needs --app {app} --from {folder / env / 'pod.yaml'}`, "
              "looks at the change, runs Terraform, and starts the release again.", file=sys.stderr)
        return False
    values, problems = build_values(pod, env, folder / env)
    if not show(problems):
        return False
    target, text = folder / env / "values.yaml", text_of(values)
    if only_check:
        # `strictSpread: false` is from releases until 26 December 2026. It leaves with the next release of each app (chart/backend/templates/_helpers.tpl)
        if not target.exists() or target.read_text(encoding="utf-8").replace("strictSpread: false\n", "") != text:
            print(f"{target}: out of date. Run: scripts/pod_values.py render --app {app} --env {env}", file=sys.stderr)
            return False
        print(f"{target}: up to date")
    else:
        target.write_text(text, encoding="utf-8")
        print(f"{target}: written")
    return True


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check pod.yaml files")
    check.add_argument("files", nargs="+")
    needs = commands.add_parser("needs", help="write needs.yaml")
    needs.add_argument("--app", required=True)
    needs.add_argument("--from", dest="sources", metavar="POD_YAML", action="append", type=Path, required=True,
                       help="may be given twice, when staging and production run different versions")
    render = commands.add_parser("render", help="write values.yaml")
    render.add_argument("--app")
    render.add_argument("--env", choices=ENVIRONMENTS)
    render.add_argument("--all", action="store_true", help="every app and environment that has a release.yaml")
    render.add_argument("--check", action="store_true", help="write nothing, only compare")
    for part in (needs, render):
        part.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help=argparse.SUPPRESS)
    options = parser.parse_args(arguments)
    if options.command == "check":
        return 0 if run_check(options.files) else 1
    if options.command == "needs":
        return 0 if run_needs(options.root, options.app, options.sources) else 1
    if options.all:
        todo = [(f.parts[-3], f.parts[-2]) for f in sorted(options.root.glob("apps/*/*/release.yaml"))]
    elif options.app and options.env:
        todo = [(options.app, options.env)]
    else:
        parser.error("render needs --app and --env, or --all")
    results = []
    for app, env in todo:
        try:
            results.append(render_one(options.root, app, env, options.check))
        except SystemExit as problem:      # a missing or broken file: say so and go on with the next app
            print(problem, file=sys.stderr)
            results.append(False)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
