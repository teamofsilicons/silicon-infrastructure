"""Starts and stops containers. It only ever touches containers with the label system-test=1."""
import io, socket, tarfile, time
import docker, httpx, psycopg
from . import base, certs, plan

d = docker.DockerClient(base_url="unix:///var/run/docker.sock", timeout=180)
LABEL = {"system-test": "1"}
# Services outside that the backends may call. All of them end at the stand-in.
OUTSIDE = ["api.postmarkapp.com", "api.twilio.com", "verify.twilio.com", "api.razorpay.com", "iris.teamofsilicons.com", "teamofsilicons.com",
           "accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com", "generativelanguage.googleapis.com", "appleid.apple.com",
           "api.openai.com", "api.anthropic.com", "receiver.example.com", "email.us-east-1.amazonaws.com"]


def mine(app=None, all_=True):
    f = {"label": ["system-test=1"] + ([f"app={app}"] if app else [])}
    return [c for c in d.containers.list(all=all_, filters=f) if c.name != "sst-runner"]


def get(name):
    try:
        c = d.containers.get(name)
    except docker.errors.NotFound:
        return None
    assert c.labels.get("system-test") == "1", f"{name} is not ours"
    return c


def remove(name):
    c = get(name)
    if c:
        c.remove(force=True, v=True)


def image(name):
    try:
        return d.images.get(name)
    except docker.errors.ImageNotFound:
        if name.startswith("sst"):
            raise RuntimeError(f"no image {name}: build it first") from None
        return d.images.pull(*name.rsplit(":", 1))


def run(name, image_, command=None, *, app=None, env=None, volumes=None, memory=256, aliases=(), read_only=False, tmp=64, start=True, part="", **kw):
    remove(name); image(image_)
    labels = LABEL | ({"app": app} if app else {}) | ({"part": part} if part else {})
    c = d.containers.create(image_, command, name=name, hostname=name, labels=labels, environment=env or {}, volumes=volumes or {}, mem_limit=f"{memory}m",
                            memswap_limit=f"{memory}m", read_only=read_only, tmpfs={"/tmp": f"size={tmp}m,mode=1777"} if read_only else None, detach=True,
                            network=base.NET, networking_config={base.NET: d.api.create_endpoint_config(aliases=list(aliases))},
                            log_config=docker.types.LogConfig(type="json-file", config={"max-size": "20m", "max-file": "2"}), **kw)
    if start:
        c.start()
    return c


def hosts():
    out = [base.host(a) for a in base.APPS] + [base.site(a)[8:] for a in base.APPS] + [f"developers.{base.DOMAIN}"] + OUTSIDE + [f"s3.{base.REGION}.amazonaws.com"]
    for a in base.APPS:
        p = plan.pod(a)
        out += [f"{b}.s3.{base.REGION}.amazonaws.com" for b in (plan.buckets(a, p) if p else [])]
        out += base.definition(a).get("outside", [])
    return sorted(set(out))


def wait(what, check, seconds=60):
    end, last = time.time() + seconds, None
    while time.time() < end:
        try:
            if check():
                return True
        except Exception as e:  # noqa: BLE001 - the reason is shown below
            last = e
        time.sleep(0.3)
    raise RuntimeError(f"{what} did not get ready in {seconds} s ({last})")


def pg(db="postgres"):
    return psycopg.connect(f"postgres://postgres:{base.secret('pg:postgres', 'hex')}@sst-postgres:5432/{db}", autocommit=True, connect_timeout=5)


def shared():
    """Postgres, Valkey, S3, the stand-in for everything outside, and the door."""
    wanted = hosts()
    door = get("sst-door")
    changed = base.load("hosts") != wanted or door is None or door.status != "running"
    if get("sst-valkey") is None:
        run("sst-valkey", "valkey/valkey:8-alpine", "valkey-server --save '' --maxmemory 64mb --maxmemory-policy allkeys-lru", memory=96)
    if get("sst-s3") is None:
        run("sst-s3", "adobe/s3mock:latest", env={"JAVA_TOOL_OPTIONS": "-Xmx256m", "COM_ADOBE_TESTING_S3MOCK_STORE_REGION": base.REGION}, memory=512)
    run("sst-standins", "sst-runner", ["standins"], memory=128, volumes={"sst-state": {"bind": "/state", "mode": "ro"}})
    run("sst-s3-front", "sst-runner", ["s3"], memory=256)
    if changed:
        certs.write(wanted)
        run("sst-door", "caddy:2-alpine", "caddy run --config /door/first.json", volumes={"sst-door": {"bind": "/door"}}, memory=192, aliases=wanted, start=False)
        open("/door/first.json", "w").write('{"admin":{"listen":"0.0.0.0:2019","origins":["sst-door:2019"]}}')
        get("sst-door").start()
        base.save("hosts", wanted)
    if get("sst-postgres") is None:
        run("sst-postgres", "postgres:18-alpine", "postgres -c max_connections=1000 -c shared_buffers=128MB -c fsync=on -c log_min_messages=warning"
            " -c ssl=on -c ssl_cert_file=/pgtls/server.crt -c ssl_key_file=/pgtls/server.key",
            env={"POSTGRES_PASSWORD": base.secret("pg:postgres", "hex"), "PGDATA": "/data/pg"}, volumes={"sst-pg": {"bind": "/data"}, "sst-pgtls": {"bind": "/pgtls", "mode": "ro"}}, memory=3072)
    wait("Postgres", lambda: pg().execute("select 1").fetchone())
    wait("the stand-in", lambda: httpx.get("http://sst-standins:9000/_health").status_code == 200)
    wait("S3", lambda: httpx.get("http://sst-s3-front:9091/").status_code == 200, 90)
    wait("the door", lambda: httpx.get("http://sst-door:2019/config/").status_code == 200)
    turn_door()


def copies(app):
    """Running copies of the server, not of its workers."""
    return sorted(c.name for c in mine(app, all_=False) if c.labels.get("part") == "server")


def paths(app):
    """`paths` of deploy/pod.yaml: a path of the backend's address that a worker answers. Ring's /rtc leads to LiveKit."""
    out = ""
    for i, x in enumerate((plan.pod(app) or {}).get("paths") or []):
        up = " ".join(sorted(f"{c.name}:{x['port']}" for c in mine(app) if c.labels.get("part") == x["worker"]))
        if up:
            out += (f"@path{i} path {x['path']} {x['path']}/*\n handle @path{i} {{\n reverse_proxy {up} {{\n lb_policy round_robin\n health_uri /\n health_interval 1s\n"
                    " health_timeout 3s\n flush_interval -1\n header_up X-Forwarded-For {client_ip}\n }\n }\n")
    return out


turned = []  # when the door got new settings. It ends its open connections then


def turn_door(without=()):
    """Points the door at the copies that run now. without: copies that are about to stop, as the cluster also takes them out first."""
    log = "log {\n output file /door/access.log {\n roll_size 200MiB\n }\n format json\n }\n"
    tls = "tls /door/door.crt /door/door.key\n"
    out = ["{\n admin 0.0.0.0:2019 {\n origins sst-door:2019\n }\n auto_https off\n log {\n level ERROR\n }\n servers {\n protocols h1 h2\n"
           f" trusted_proxies static {base.RUNNER_IP}/32\n }}\n}}\n"]
    known = {base.site("accounts")[8:]}
    every = {a: [f"{c}:8080" for c in sorted(x.name for x in mine(a) if x.labels.get("part") == "server" and x.name not in without)] for a in base.APPS}
    for a, up in every.items():
        known.add(base.host(a))
        size = ((plan.pod(a) or {}).get("max_request_mb") or 0)
        limit = f"request_body {{\n max_size {size + 1}MB\n }}\n" if size else ""
        # No second try: when a stopping copy drops a request, the test has to see it.
        proxy = (f"reverse_proxy {' '.join(up)} {{\n lb_policy round_robin\n health_uri /readyz\n health_interval 1s\n health_timeout 3s\n flush_interval -1\n"
                 " header_up X-Forwarded-For {client_ip}\n }\n") if up else 'respond "no copy of this backend runs" 503\n'
        out.append(f"https://{base.host(a)} {{\n {tls}{log}{limit}{paths(a)}{proxy}}}\n")
        if a == "accounts":
            wk = f"handle /.well-known/* {{\n {proxy} }}\n handle {{\n respond \"the website of accounts\"\n }}\n"
            out.append(f"https://{base.site(a)[8:]} {{\n {tls}{log}{wk}}}\n")
    for h in hosts():
        if h in known:
            continue
        if h.endswith(".amazonaws.com") and "s3." in h:
            b = h.split(".s3.")[0] if ".s3." in h else ""
            rw = f"rewrite * /{b}{{uri}}\n " if b else ""
            out.append(f"https://{h} {{\n {tls}{log}{rw}reverse_proxy sst-s3-front:9091\n}}\n")
        else:
            out.append(f"https://{h} {{\n {tls}{log}reverse_proxy sst-standins:9000\n}}\n")
    for a, up in every.items():
        out.append(f"http://:{base.local_port(a)} {{\n {log}" + (f"reverse_proxy {' '.join(up)} {{\n lb_policy round_robin\n health_uri /readyz\n health_interval 1s\n flush_interval -1\n"
                   f" header_up Host {base.host(a)}\n header_up X-Forwarded-Proto https\n }}\n" if up else 'respond "no copy" 503\n') + "}\n")
    turned.append(time.time())
    r = httpx.post("http://sst-door:2019/load", content="".join(out), headers={"Content-Type": "text/caddyfile"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"the door refused its settings: {r.text[:600]}")


def database(app, p):
    if not (p.get("needs") or {}).get("postgres"):
        return
    key = base.app_id(app).replace("-", "_")
    users = [key] + [plan.db_user(key, u) for u in plan.names(p["needs"].get("postgres_users"))]
    with pg() as c:
        for u in users:
            pw = base.secret("pg:" + u, "hex")
            if not c.execute("select 1 from pg_roles where rolname=%s", (u,)).fetchone():
                c.execute(f"create role \"{u}\" login password '{pw}' nosuperuser nobypassrls")
        if not c.execute("select 1 from pg_database where datname=%s", (key,)).fetchone():
            owner = f"{key}_migrator" if f"{key}_migrator" in users else key  # owner_of in scripts/pod_values.py
            c.execute(f'create database "{key}" owner "{owner}"')
    hook = base.definition(app).get("database")
    if hook:
        with pg(key) as c:
            hook(plan.Values(app, p), c)


def files(app, p):
    for b in plan.buckets(app, p):
        r = httpx.put(f"http://sst-s3:9090/{b}")
        assert r.status_code in (200, 409), f"bucket {b}: {r.status_code} {r.text[:200]}"
        # Every bucket on AWS keeps old versions (silicon-infrastructure/terraform/README.md).
        on = httpx.put(f"http://sst-s3:9090/{b}?versioning", content='<VersioningConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Status>Enabled</Status></VersioningConfiguration>')
        assert on.status_code == 200, f"versions of bucket {b}: {on.status_code} {on.text[:200]}"


def common():
    return dict(volumes={"sst-ca": {"bind": "/etc/ssl/certs", "mode": "ro"}}, read_only=True, cap_drop=["ALL"], security_opt=["no-new-privileges"])


def start_app(app):
    p = plan.pod(app)
    img_ = image(f"sst/{app}:{plan.commit(app)}")
    server, migrate, problems = plan.settings(app)
    for x in problems:
        base.finding(app, x)
    database(app, p)
    files(app, p)
    if p.get("migrate"):
        c = run(f"sst-{app}-migrate", img_.id, p["migrate"][1:], app=app, env=migrate, memory=256, **common(), entrypoint=p["migrate"][0])
        code = c.wait(timeout=180)["StatusCode"]
        if code:
            raise RuntimeError(f"migrate failed ({code}):\n{tail(c)}")
        c.remove(force=True)
    after = base.definition(app).get("after_migrate")
    if after:
        with pg(base.app_id(app).replace("-", "_")) as c:
            after(plan.Values(app, p), c)
    started = []
    for name, img, command, size, health, only in plan.programs(app):
        env = dict(server)
        if only is not None:
            env = {k: v for k, v in server.items() if k not in plan.names(p.get("secrets"))}
            given = base.definition(app)["settings"](plan.Values(app, p))
            env |= {reads: given.get(stored, given.get(reads, "")) for reads, stored in (only.items() if isinstance(only, dict) else ((x, x) for x in only))}
        env |= plan.worker_env(app, name) if name else {}
        n = plan.copies(next(w for w in p["workers"] if w["name"] == name) if name else p)
        for i in range(1, n + 1):
            cname = f"sst-{app}-{name + '-' if name else ''}{i}"
            run(cname, img, command[1:], entrypoint=command[0], app=app, part=name or "server", env=env, memory=plan.mb(size.get("memory_limit"), "256Mi"),
                tmp=plan.mb(size.get("tmp"), "64Mi"), aliases=[f"{app}-{name}" if name else app], nano_cpus=1_000_000_000, **common())
            started.append((cname, health))
            beside = base.definition(app).get("via_localhost")
            if beside:  # a tiny helper in the same network box, so that http://localhost:PORT leads to the door
                remove(cname + "-side")
                d.containers.run("sst-runner", ["side"] + [str(base.local_port(x)) for x in beside], name=cname + "-side", labels=LABEL | {"app": app, "part": "side"},
                                 network_mode=f"container:{cname}", mem_limit="48m", detach=True, volumes={})
                base.finding(app, "ignores the system's certificates (only the list built into the program). It reaches the test's backends through a detour, not as on the cluster")
    now = {n for n, _ in started}
    for c in mine(app):  # a copy from an earlier start with more copies
        if c.name.removesuffix("-side") not in now:
            c.remove(force=True, v=True)
    return started


def ready(name, seconds=40, port=None):
    """Answers on /readyz, or has this port open."""
    c = get(name)

    def check():
        c.reload()
        if c.status == "exited":
            raise SystemExit(f"{name} stopped with code {c.attrs['State']['ExitCode']}:\n{tail(c)}")
        if port:
            socket.create_connection((name, port), 3).close()
            return True
        r = httpx.get(f"http://{name}:8080/readyz", timeout=3)
        if 200 < r.status_code < 300:
            base.finding(name.split("-")[1], f"/readyz answers {r.status_code}. The load balancer on AWS takes only 200, so it would send this copy nothing")
        elif r.status_code != 200:
            raise RuntimeError(f"/readyz says {r.status_code} {r.text[:200]}")
        return True
    wait(name, check, seconds)


def tail(c, n=40):
    return c.logs(tail=n).decode(errors="replace")[-6000:]


def put(c, path, data):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        i = tarfile.TarInfo(path.rsplit("/", 1)[1]); i.size = len(data); i.mode = 0o644
        t.addfile(i, io.BytesIO(data))
    c.put_archive(path.rsplit("/", 1)[0], b.getvalue())


def start_again(name, seconds=40):
    """Starts a stopped copy. Its little helper shares its network box, which is a new one now, so the helper starts again too."""
    get(name).start()
    if get(name + "-side"):
        get(name + "-side").restart(timeout=1)
    ready(name, seconds)


def save_logs(show=()):
    """The logs of all containers go to results/logs, so that nobody has to ask for them. show: print the warnings of these apps."""
    import re
    folder = base.RESULTS / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    for c in sorted(mine(), key=lambda c: c.name):
        text = c.logs(tail=1500, timestamps=False).decode(errors="replace")
        (folder / f"{c.name}.log").write_text(text)
        if c.labels.get("app") in show and c.labels.get("part") != "side":
            found = [x for x in text.splitlines() if re.search(r"ERROR|WARN|error|panicked", x)]
            for x in found[-3:]:
                print(f"log   {c.name}: {x[:600]}")
