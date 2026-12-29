#!/usr/bin/env python3
"""Runs inside the trial cluster (run.sh starts it). It is a stand-in for GitHub: git over HTTP, commit statuses, starting a
workflow. And it makes the releases with the same commands as .github/workflows/deploy.yml. Everything else is real: Argo CD,
the chart, the sample app, release.py, record_release.py, setup.sh. Seven apps, side by side: one for each way a release can go, and one that moves from an old server.
Next to them the pod that puts the old databases into the new server (move/pod.sh)."""
import base64
import collections
import contextlib
import datetime
import hashlib
import http.client
import http.server
import itertools
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, "/repo/tests/move")
from test_fetch import Storage  # noqa: E402  pylint: disable=wrong-import-position,import-error

HOST, REPO = "github.trial.svc", "teamofsilicons/silicon-infrastructure"
WORK = Path("/tmp/work")
SERVER, COPY, KEY, TOOLS = WORK / f"git/{REPO}.git", WORK / "copy", WORK / "key.pem", WORK / "bin"
APPS = ("good", "never", "crash", "errors", "migrate", "alone", "moves")
BEGAN, LOCK, NUMBERS = time.time(), threading.Lock(), itertools.count(1)
failures, finished = [], []
asked = collections.Counter()                                    # what the stand-in for GitHub was asked, with its answer
MOVES = "paused: true\nmove_data:\n  commands: [[/server, move-data, /old/first.txt], [/server, move-data, /old/more/second.txt]]\n"


def say(app, text):
    now = int(time.time() - BEGAN)
    print(f"{now // 60:2}:{now % 60:02} {app:8} {text}", flush=True)


def check(app, right, text):
    say(app, ("ok      " if right else "FAILED  ") + text)
    if not right:
        failures.append(f"{app}: {text}")


def run(*command, give=None, env=None, limit=300, fine=True, folder=WORK):
    done = subprocess.run([str(c) for c in command], input=give, capture_output=True, text=True, timeout=limit, check=False, cwd=folder, env={**os.environ, **(env or {})})
    if fine and done.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, command))[:200]}\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}")
    return done.stdout if fine else done


def k(*command, **options):
    return run("kubectl", *command, **options)


def get(*command):
    return json.loads(k("get", *command, "-o", "json"))


def seconds(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------- the stand-in for GitHub and for AWS

def commit(app, number):
    return hashlib.sha1(f"{app} {number}".encode()).hexdigest()


ORDER = {commit(app, n): n for app in APPS for n in (1, 2)}
statuses, runs, answers = {}, {}, {app: [] for app in APPS}     # answers: (time, code, pod) of a visitor, 5 a second for each app


def record_release(inputs, number):
    """What record-release.yml does: a fresh copy of the repo, then the script."""
    folder, output = WORK / f"run-{number}", WORK / f"output-{number}"
    with LOCK:
        run("git", "clone", "-q", SERVER, folder)
        env = {k.upper(): v for k, v in inputs.items()} | {"GITHUB_TOKEN": "t", "GITHUB_OUTPUT": str(output), "GITHUB_ACTIONS": "true", "GITHUB_API_URL": "http://localhost:8080/api/v3"}
        done = run(sys.executable, folder / "deploys/record_release.py", env=env, fine=False, folder=folder)
    if done.returncode:
        print(done.stdout + done.stderr, flush=True)
    found = re.search(r"^answer=(.*)$", output.read_text() if output.exists() else "", re.M)
    runs[number] = {"status": "completed", "conclusion": "failure" if done.returncode else "success", "answer": found and found[1]}


class GitHub(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, code, what, kind="application/json"):
        data = what if isinstance(what, bytes) else json.dumps(what).encode()
        asked[f"{self.command} {self.path.split('?')[0]} -> {code}"] += 1
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        if "chunked" in self.headers.get("Transfer-Encoding", ""):
            data = b""
            while size := int(self.rfile.readline().strip() or b"0", 16):
                data += self.rfile.read(size)
                self.rfile.readline()
            self.rfile.readline()
            return data
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def git(self, path, query, data):
        if not self.headers.get("Authorization"):                # Argo CD must sign in with the cluster App's token
            asked[f"{self.command} {path} -> 401, no sign-in"] += 1
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="git"')
            self.send_header("Content-Length", "0")
            return self.end_headers()
        env = {"GIT_PROJECT_ROOT": str(WORK / "git"), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": self.command,
               "CONTENT_TYPE": self.headers.get("Content-Type", ""), "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
               "GIT_PROTOCOL": self.headers.get("Git-Protocol", ""), "REMOTE_USER": "x", "CONTENT_LENGTH": str(len(data))}
        done = subprocess.run(["git", "http-backend"], input=data, capture_output=True, check=False, env={**os.environ, **env})
        head, _, rest = done.stdout.partition(b"\r\n\r\n")
        fields = dict(line.split(": ", 1) for line in head.decode().split("\r\n") if ": " in line)
        self.answer(int(fields.get("Status", "200").split()[0]), rest, fields.get("Content-Type", "text/plain"))

    def do_GET(self):  # noqa: N802
        data = self.body()
        address = urllib.parse.urlsplit(self.path)
        path, query = address.path, dict(urllib.parse.parse_qsl(address.query))
        if ".git/" in path:
            return self.git(path, address.query, data)
        if found := re.fullmatch(r"/numbers/(\w+)", path):
            part = [code for at, code, _ in answers[found[1]] if float(query["from"]) <= at < float(query["to"])]
            return self.answer(200, {"requests": len(part), "errors": sum(code >= 500 for code in part)})
        path = path.removeprefix("/api/v3")
        if re.fullmatch(r"/app/installations/\d+/access_tokens", path):
            header, claims, signature = self.headers["Authorization"].split()[1].split(".")
            with tempfile.NamedTemporaryFile(dir=WORK) as file:      # its own file each: many ask at the same time
                file.write(base64.urlsafe_b64decode(signature + "=="))
                file.flush()
                right = subprocess.run(["openssl", "dgst", "-sha256", "-verify", f"{KEY}.pub", "-signature", file.name], input=f"{header}.{claims}".encode(),
                                       capture_output=True, check=False).returncode == 0
            until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
            return self.answer(201 if right else 401, {"token": "short-lived", "expires_at": until.strftime("%Y-%m-%dT%H:%M:%SZ")})
        if path.endswith("/dispatches"):
            number = next(NUMBERS)
            runs[number] = {"status": "in_progress", "conclusion": None}
            threading.Thread(target=record_release, args=(json.loads(data)["inputs"], number), daemon=True).start()
            return self.answer(200, {"workflow_run_id": number, "run_url": "", "html_url": ""})
        if found := re.search(r"/actions/runs/(\d+)(/artifacts)?$", path):
            one = runs[int(found[1])]
            return self.answer(200, {"artifacts": [{"name": one["answer"]}]} if found[2] else {k: one[k] for k in ("status", "conclusion")})
        if found := re.fullmatch(r"/repos/example/(\w+)/statuses/(\w+)", path):
            status = json.loads(data) | {"created_at": time.time()}
            statuses.setdefault(found[2], []).insert(0, status)
            say(found[1], f"status of version {ORDER[found[2]]}: {status['state']}, {status['description']}")
            return self.answer(201, {})
        if found := re.fullmatch(r"/repos/example/\w+/commits/(\w+)/statuses", path):
            return self.answer(200, statuses.get(found[1], []))
        if found := re.fullmatch(r"/repos/example/\w+/compare/(\w+)\.\.\.(\w+)", path):
            a, b = ORDER.get(found[1], 99), ORDER.get(found[2], 0)
            return self.answer(200, {"status": "ahead" if b > a else "behind" if b < a else "identical"})
        if found := re.fullmatch(r"/repos/example/(\w+)/contents/deploy/pod.yaml", path):
            return self.answer(200, pod_yaml(found[1]).encode(), "text/plain")
        if path == "/installation/token":
            return self.answer(200, {})
        return self.answer(404, {"message": path})

    do_POST = do_DELETE = do_GET


def visitor(app):
    """Somebody who asks for the start page 5 times a second, with a new connection each time."""
    while True:
        start, code, pod = time.time(), 0, None
        with contextlib.suppress(OSError, http.client.HTTPException, ValueError):
            connection = http.client.HTTPConnection(f"{app}.{app}.svc", 8080, timeout=3)
            connection.request("GET", "/")
            answer = connection.getresponse()
            code, pod = answer.status, json.loads(answer.read() or b"{}").get("pod")
            connection.close()
        answers[app].append((start, code, pod))
        time.sleep(max(0, 0.2 - (time.time() - start)))


def load_balancers():
    """Stands for AWS: gives every Ingress an address, because Argo CD waits for one."""
    while True:
        with contextlib.suppress(Exception):
            for one in get("ingress", "-A")["items"]:
                if not one["status"].get("loadBalancer"):
                    k("-n", one["metadata"]["namespace"], "patch", "ingress", one["metadata"]["name"], "--subresource=status", "--type=merge",
                      "-p", '{"status":{"loadBalancer":{"ingress":[{"hostname":"lb.example.com"}]}}}')
        time.sleep(2)


memory = {}


def measure():
    while True:
        for namespace in ("argocd", "external-secrets"):
            for line in run("kubectl", "-n", namespace, "top", "pod", "--no-headers", fine=False).stdout.splitlines():
                name, _, used = line.split()[:3]
                name = re.sub(r"(-[0-9a-f]{8,10}-\w{5}|-0)$", "", name)
                memory[name] = max(memory.get(name, 0), int(used.rstrip("Mi")))
        time.sleep(10)


# ---------------------------------------------------------------- preparing

def pod_yaml(app):
    text = Path("/repo/sample-app/deploy/pod.yaml").read_text(encoding="utf-8")
    if app == "alone":                                           # never two copies: the old one stops first
        text = text.replace("scale: { min: 1, max: 5, cpu_percent: 70 }\n", "scale: { min: 1, max: 1 }\nupdate: stop_first\n", 1)
    return text.replace("name: sample\n", f"name: {app}\n", 1).replace("backend.sample.", f"backend.{app}.")


def prepare():
    WORK.mkdir()                                                 # every program runs in here, never in the repo
    for folder in (SERVER.parent, TOOLS):
        folder.mkdir(parents=True)
    run("openssl", "genrsa", "-out", KEY, "2048")
    run("openssl", "rsa", "-in", KEY, "-pubout", "-out", f"{KEY}.pub")
    images = {}
    for line in Path("/images/list").read_text().splitlines():
        repository, digest, version = line.split()
        app = repository.split("/")[1].removesuffix("-renderer")
        images.setdefault(repository, {}).setdefault(digest, []).extend(commit(app, n) for n in (1, 2) if version == "renderer" or (n == 1) == (version == "one"))
    (WORK / "images.json").write_text(json.dumps(images))
    (TOOLS / "aws").write_text(f"""#!{sys.executable}
import json, sys
a = sys.argv
if a[1] == "ssm":
    print(json.dumps({{"app_id": 1, "installation_id": 2, "private_key": open("{KEY}").read()}}))
else:
    digest = a[a.index("--image-ids") + 1].split("=")[1]
    tags = json.load(open("{WORK}/images.json")).get(a[a.index("--repository-name") + 1], {{}}).get(digest)
    if tags is None:
        sys.exit("ImageNotFoundException")
    print(json.dumps({{"imageDetails": [{{"imageDigest": digest, "imageTags": tags}}]}}))
""")
    (TOOLS / "aws").chmod(0o755)
    os.environ["PATH"] = f"{TOOLS}:{os.environ['PATH']}"
    run("git", "config", "--global", "user.name", "trial")
    run("git", "config", "--global", "user.email", "trial@example.com")
    run("git", "config", "--global", "safe.directory", "*")
    # A copy of this repo with the stand-in's address and shorter times. Everything else stays as it is.
    COPY.mkdir()
    for name in ("argocd", "chart", "deploys", "move", "platform", "scripts"):
        shutil.copytree(f"/repo/{name}", COPY / name)
    (COPY / "argocd/production/platform.yaml").unlink(missing_ok=True)     # AWS's parts, not in this test
    for file in (COPY / "argocd").rglob("*.yaml"):
        text = file.read_text().replace(f"https://github.com/{REPO}.git", f"http://{HOST}/{REPO}.git")
        text = text.replace("appID: $github-appID", f"enterpriseBaseURL: http://{HOST}/api/v3\n    appID: $github-appID")
        text = text.replace("            platform:\n", "            progressDeadlineSeconds: 60\n            platform:\n              watch: { minutes: 2, "
                            f"errorsFrom: 'http://{HOST}:443/numbers/{{{{ index .path.segments 1 }}}}' }}\n")
        file.write_text(text)
    (COPY / "deploys/known-apps.json").write_text(json.dumps({app: f"example/{app}" for app in APPS}))
    for app in APPS:
        folder = COPY / f"apps/{app}/production"
        folder.mkdir(parents=True)
        (folder / "settings.yaml").write_text("env: { SAMPLE_GREETING: Hello }\n" + ("" if app in ("alone", "moves") else "scale: { min: 2 }\n")
                                              + (MOVES if app == "moves" else ""))
        (WORK / f"{app}.yaml").write_text(pod_yaml(app))
        run(sys.executable, COPY / "scripts/pod_values.py", "needs", "--app", app, "--from", WORK / f"{app}.yaml")
    run("git", "init", "-q", "-b", "main", COPY)
    run("git", "-C", COPY, "add", "-A")
    run("git", "-C", COPY, "commit", "-qm", "start")
    run("git", "clone", "-q", "--bare", COPY, SERVER)
    for port in (8080, 443):
        threading.Thread(target=http.server.ThreadingHTTPServer(("", port), GitHub).serve_forever, daemon=True).start()
    for work in (load_balancers, measure):
        threading.Thread(target=work, daemon=True).start()


def install():
    """External Secrets with made-up secrets, the databases, and Argo CD with our own setup.sh."""
    run("helm", "repo", "add", "external-secrets", "https://charts.external-secrets.io")
    run("helm", "install", "external-secrets", "external-secrets/external-secrets", "--version", "3.0.0", "-n", "external-secrets", "--create-namespace",
        "--set", "webhook.create=false,certController.create=false", "--wait", "--timeout", "4m")
    address = "postgres://postgres:test-only@postgres.trial.svc:5432/"
    data = [{"key": f"/silicon/production/{app}/{name}", "value": address + app} for app in APPS for name in ("DATABASE_URL", "SAMPLE_MIGRATOR_DATABASE_URL")]
    store = {"apiVersion": "external-secrets.io/v1", "kind": "ClusterSecretStore", "metadata": {"name": "aws"}, "spec": {"provider": {"fake": {"data": data}}}}
    k("apply", "-f", "-", give=json.dumps(store))
    for app in APPS:
        k("-n", "trial", "exec", "postgres", "--", "createdb", "-U", "postgres", app)
    say("cluster", "External Secrets and databases are ready")
    folder = "/var/run/secrets/kubernetes.io/serviceaccount"
    k("config", "set-cluster", "trial", "--server=https://kubernetes.default.svc", f"--certificate-authority={folder}/ca.crt")
    k("config", "set-credentials", "trial", f"--token={Path(folder, 'token').read_text()}")
    k("config", "set-context", "trial", "--cluster=trial", "--user=trial")
    # EKS brings these kinds. Here they are only names, so setup.sh can create them, but no servers come from them.
    for kind, plural, group in (("NodeClass", "nodeclasses", "eks.amazonaws.com"), ("NodePool", "nodepools", "karpenter.sh")):
        anything = {"openAPIV3Schema": {"type": "object", "x-kubernetes-preserve-unknown-fields": True}}
        k("apply", "-f", "-", give=json.dumps({"apiVersion": "apiextensions.k8s.io/v1", "kind": "CustomResourceDefinition", "metadata": {"name": f"{plural}.{group}"}, "spec": {
            "group": group, "scope": "Cluster", "names": {"kind": kind, "plural": plural}, "versions": [{"name": "v1", "served": True, "storage": True, "schema": anything}]}}))
    k("wait", "--for=condition=Established", "crd", "nodeclasses.eks.amazonaws.com", "nodepools.karpenter.sh", "--timeout=30s")
    (WORK / "settings.json").write_text(json.dumps({   # what Terraform would say
        "registry": "registry.test:5000", "region": "eu-west-1", "bucket-prefix": "example", "bucket-names": "{}", "load-balancer-cidrs": '["10.42.0.0/16"]',
        "data-cidrs": '["10.42.0.0/16"]', "s3-cidrs": "[]", "network-cidr": "10.42.0.0/16", "package-checker": "", "certificates": "[]", "certificate-zone": "", "certificate-zone-id": "", "log-group": "none",
        "platform": json.dumps({"cpuLimits": {"normal": 4, "calls": 4}, "publicAddresses": True, "internalLoadBalancer": False, "certificates": False})}))
    print(run("bash", COPY / "argocd/install/setup.sh", "trial", limit=600, env={
        "SETTINGS": str(WORK / "settings.json"), "REPOSITORY": f"http://{HOST}/{REPO}.git", "GITHUB_API": f"http://{HOST}/api/v3"})[-900:])
    check("cluster", sorted(p["metadata"]["name"] for p in get("nodepools.karpenter.sh")["items"]) == ["calls", "normal"], "setup.sh made the two groups of servers before Argo CD")
    say("cluster", "Argo CD is ready")
    # Argo CD must read our repo and make the ApplicationSet by itself. If it doesn't, nothing else can work, so the test ends here and says why.
    begun = time.time()
    while k("-n", "argocd", "get", "applicationset", "backends", fine=False).returncode:
        if time.time() - begun > 180:
            check("cluster", False, "Argo CD installs what is in argocd/production")
            why = [f"What Argo CD asked our stand-in for GitHub: {dict(asked)}", "root: " + json.dumps(get("-n", "argocd", "application", "root").get("status"))[:6000],
                   k("-n", "argocd", "get", "pod,appproject,applicationset", "-o", "wide", fine=False).stdout]
            for part in ("deploy/argocd-repo-server", "statefulset/argocd-application-controller"):
                lines = k("-n", "argocd", "logs", part, "--tail=400", fine=False).stdout.splitlines()
                bad = [line for line in lines if re.search(r'"level":"(error|warning|fatal)"|level=(error|warning|fatal)|"root"|/root', line)]
                why.append(f"--- {part}\n" + "\n".join(line[:700] for line in (bad or lines)[-14:]))
            print("\n\n".join(why), flush=True)     # flush, because os._exit throws away what isn't printed yet
            os._exit(1)
        time.sleep(3)
    check("cluster", True, f"Argo CD installs what is in argocd/production, after {time.time() - begun:.0f} s")


# ---------------------------------------------------------------- the releases

def script(app, *arguments):
    """release.py, exactly as deploy.yml calls it."""
    output = WORK / f"answer-{app}"
    output.write_text("")
    done = run(sys.executable, "/repo/deploys/release.py", *arguments, fine=False, limit=1500, env={
        "GITHUB_API_URL": "http://localhost:8080/api/v3", "GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": f"example/{app}", "GITHUB_OUTPUT": str(output)})
    return done.returncode, dict(line.split("=", 1) for line in output.read_text().splitlines()), done.stdout + done.stderr


def release(app, number):
    images = json.loads((WORK / "images.json").read_text())
    wanted = commit(app, number)
    digests = {name: next(d for d, tags in images[repo].items() if wanted in tags)
               for name, repo in (("server", f"silicon/{app}"), ("renderer", f"silicon/{app}-renderer"))}
    code, answer, text = script(app, "record", "--action", "release", "--app", app, "--commit", wanted, "--images", json.dumps(digests))
    if code:
        raise RuntimeError(text)
    return answer


def wait(app, answer, limit=900):
    code, _, text = script(app, "wait", "--commit", answer["commit"], "--released-at", answer["released_at"], "--limit", str(limit))
    return code, text


def back(app, *arguments):
    code, answer, text = script(app, "record", "--action", "back", "--app", app, *arguments)
    if code:
        raise RuntimeError(text)
    return answer


def sets(app):
    """The server's ReplicaSets, the oldest first."""
    found = [r for r in get("-n", app, "replicaset", "-l", "app.kubernetes.io/component=server")["items"]]
    return sorted(found, key=lambda r: r["metadata"]["creationTimestamp"])


def job(app, name):
    return [j for j in get("-n", app, "job")["items"] if j["metadata"]["name"].startswith(name)]


def why_no_mark(app):
    """Asks Argo CD about each part of the rule for a green mark, one by one (argocd/install/notifications.yaml)."""
    one = get("-n", "argocd", "application", app)
    status = one.get("status", {})
    print(f"--- why {app} got no mark\nannotations: {json.dumps(one['metadata'].get('annotations'))}\nsummary: {json.dumps(status.get('summary'))}\nsync: {json.dumps(status.get('sync'))[:900]}\n"
          f"commits: {run('git', '-C', SERVER, 'log', '-6', '--format=%h %cI %s')}", flush=True)
    rules = json.loads(k("-n", "argocd", "get", "configmap", "argocd-notifications-cm", "-o", "json"))
    rule = re.search(r"- when: >-\n(.*?)\n\s*oncePer", rules["data"]["trigger.release-ready"], re.S)[1]
    parts = [p.strip().removeprefix("and ") for p in rule.strip().splitlines()]
    rules["data"] = {f"trigger.part-{n}": f"- when: {json.dumps(p)}\n  send: [x]\n" for n, p in enumerate(parts)} | {"template.x": "message: x"}
    rules["metadata"] = {"name": "argocd-notifications-cm", "namespace": "argocd"}
    pod = get("-n", "argocd", "pod", "-l", "app.kubernetes.io/name=argocd-notifications-controller")["items"][0]["metadata"]["name"]
    k("-n", "argocd", "exec", "-i", pod, "--", "sh", "-c", "cat > /dev/shm/parts.yaml", give=json.dumps(rules))
    for n, part in enumerate(parts):
        done = k("-n", "argocd", "exec", pod, "--", "argocd", "admin", "notifications", "trigger", "run", f"part-{n}", app, "--config-map", "/dev/shm/parts.yaml", "--secret", ":empty", fine=False)
        print(f"{part}\n    {' '.join((done.stdout + done.stderr).split())[-600:]}", flush=True)
    logs = k("-n", "argocd", "logs", pod, "--tail=3000", fine=False).stdout.splitlines()
    print("\n".join(line[:600] for line in logs if '"level":"error"' in line or '"level":"warning"' in line)[-3000:], flush=True)


def first_release(app):
    begun = time.time()
    code, text = wait(app, release(app, 1), 420 if os.environ.get("ONLY") else 900)
    if code:
        with LOCK:
            try:
                why_no_mark(app)
            except Exception as error:   # only extra words: the result stays the one below
                print("the questions didn't work:", error, flush=True)
        print(text, k("-n", "argocd", "get", "application", app, "-o", "jsonpath={.status.operationState.message} {.status.health}", fine=False).stdout,
              k("-n", app, "get", "pod,job,externalsecret", fine=False).stdout, flush=True)
        raise RuntimeError("the first release did not go through")
    check(app, True, f"first release is live and watched after {time.time() - begun:.0f} s")
    threading.Thread(target=visitor, args=(app,), daemon=True).start()
    time.sleep(3)


def bad_release(app, words, *, disturbs):
    """Version 2 is broken. It must turn red, and version 1 must come back."""
    old, begun = sets(app)[-1], time.time()
    answer = release(app, 2)
    code, text = wait(app, answer)
    red = time.time()
    check(app, code == 1 and words in text, f"version 2 turned red after {red - begun:.0f} s: {text.strip().splitlines()[-1]}")
    after = back(app, "--failed", answer["commit"])
    check(app, after["commit"] == commit(app, 1), "the way back leads to version 1")
    code, text = wait(app, after)
    check(app, code == 0, f"version 1 is live again {time.time() - red:.0f} s after the red status, {time.time() - begun:.0f} s after the start")
    time.sleep(2)
    seen = [a for a in answers[app] if a[0] >= begun]
    wrong = [a for a in seen if a[1] != 200]
    right = [a for a in seen[-10:] if a[1] == 200 and (a[2] or "").startswith(old["metadata"]["name"])]
    check(app, len(right) == 10, "the last 10 answers all came from version 1")
    if disturbs:
        check(app, bool(wrong), f"from the first wrong answer to the last one: {wrong[-1][0] - wrong[0][0]:.0f} s ({len(wrong)} of {len(seen)} answers)" if wrong else "no wrong answer at all")
    else:
        check(app, not wrong, f"visitors noticed nothing: {len(wrong)} of {len(seen)} answers were wrong")
    return old, begun


def good():
    first_release("good")
    begun = time.time()
    answer = release("good", 2)
    code, text = wait("good", answer)
    ended = time.time()
    check("good", code == 0, f"version 2 is live and watched after {ended - begun:.0f} s {'' if code == 0 else text}")
    migrate, new = job("good", "good-migrate")[0], sets("good")[-1]
    check("good", seconds(migrate["status"]["completionTime"]) <= seconds(new["metadata"]["creationTimestamp"]), "migrate was done before the first new copy")
    watched = job("good", f"watch-{answer['commit'][:8]}")
    green = next(s for s in statuses[answer["commit"]] if s["state"] == "success")
    check("good", len(watched) == 1 and seconds(watched[0]["status"]["completionTime"]) <= green["created_at"] + 1, "green came only after the watch had ended")
    check("good", len(job("good", "watch-")) == 1, "the watch job of version 1 is gone")
    # The newest is first. Yellow comes when the new copies are ready, and says to the workflow: now the website.
    check("good", [s["state"] for s in statuses[commit("good", 2)]] == ["success", "pending"], "a release has exactly two statuses: ready, then watched")
    # Argo CD waits for the watch job only to remove the one of the release before. The very first release has none, so it gets only the green one.
    check("good", [s["state"] for s in statuses[commit("good", 1)]] == ["success"], "the very first release of an app has only the last one")
    yellow = statuses[answer["commit"]][-1]
    check("good", seconds(watched[0]["status"]["startTime"]) <= yellow["created_at"] + 1 and yellow["created_at"] < seconds(watched[0]["status"]["completionTime"]),
          f"yellow came while it was being watched, {yellow['created_at'] - seconds(watched[0]['status']['startTime']):.0f} s after the watch began")
    wrong = [a for a in answers["good"] if begun <= a[0] <= ended and a[1] != 200]
    check("good", not wrong, f"visitors noticed nothing: {len(wrong)} wrong answers in {ended - begun:.0f} s")
    # Changes by hand. Argo CD looks after everything that our files say. Something that was only added is none of that.
    def server():
        return get("-n", "good", "deployment", "good")["spec"]["template"]["spec"]["containers"][0]
    before = server()["resources"]["limits"]["memory"]
    k("-n", "good", "set", "resources", "deployment/good", "--containers", server()["name"], "--limits=memory=99Mi")
    check("good", server()["resources"]["limits"]["memory"] == "99Mi", "somebody changed a limit by hand")
    k("-n", "good", "delete", "service", "good-renderer")
    begun, right = time.time(), {}
    while time.time() - begun < 90 and len(right) < 2:
        if "limit" not in right and server()["resources"]["limits"]["memory"] == before:
            right["limit"] = round(time.time() - begun)
        if "service" not in right and k("-n", "good", "get", "service", "good-renderer", fine=False).returncode == 0:
            right["service"] = round(time.time() - begun)
        time.sleep(1)
    check("good", len(right) == 2, f"a changed limit and a deleted service were put right, after so many seconds: {right}")
    # A person goes back: starts record-release.yml on GitHub's page, with the first characters of the commit.
    begun = time.time()
    record_release({"action": "back", "app": "good", "commit": commit("good", 1)[:9]}, "by-hand")
    found = re.fullmatch(r"recorded-([0-9a-f]{40})-(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z", runs["by-hand"]["answer"] or "")
    if not found:
        raise RuntimeError(f"going back by hand was not recorded: {runs['by-hand']}")
    wanted, y, mo, d, h, mi, s = found.groups()
    after = {"commit": wanted, "released_at": f"{y}-{mo}-{d}T{h}:{mi}:{s}Z"}
    code, _ = wait("good", after)
    check("good", code == 0 and after["commit"] == commit("good", 1), f"going back by hand took {time.time() - begun:.0f} s")
    # A server is replaced while a release is watched: the watch must not call that trouble.
    answer = release("good", 2)
    while not [j for j in job("good", "watch-") if j["metadata"]["name"].startswith(f"watch-{answer['commit'][:8]}") and j["status"].get("active")]:
        time.sleep(2)
    time.sleep(10)
    pod = get("-n", "good", "pod", "-l", "app.kubernetes.io/component=watch", "--field-selector=status.phase=Running")["items"][0]["metadata"]["name"]
    eviction = {"apiVersion": "policy/v1", "kind": "Eviction", "metadata": {"name": pod, "namespace": "good"}}
    k("create", "--raw", f"/api/v1/namespaces/good/pods/{pod}/eviction", "-f", "-", give=json.dumps(eviction))
    code, text = wait("good", answer)
    check("good", code == 0, f"the watch went on after its pod was moved to another server {'' if code == 0 else text}")


def never():
    first_release("never")
    bad_release("never", "did not get ready", disturbs=False)


def crash():
    first_release("crash")
    bad_release("crash", "crashed", disturbs=True)


def errors():
    first_release("errors")
    bad_release("errors", "too many error answers", disturbs=True)


def migrate():
    first_release("migrate")
    before = len(sets("migrate"))
    bad_release("migrate", "migrate did not finish", disturbs=False)
    check("migrate", len(sets("migrate")) == before, "no new copy was ever started")


def alone():
    """With `update: stop_first` the old copy is gone when the new one turns out to be broken. It must be started again."""
    first_release("alone")
    bad_release("alone", "did not get ready", disturbs=True)
    versions = [a[2] for a in answers["alone"] if a[2]]
    check("alone", len({v.rsplit("-", 1)[0] for v in versions}) == 1, "no visitor ever saw the broken version")


class Shelf(Storage):
    """A stand-in for S3 that hangs up once in the middle of every file. On port 5432, because the network rules let pods go there inside the cluster."""
    shelf, broke = {}, set()

    def do_GET(self):  # noqa: N802
        self.data = self.shelf[self.path.split("?")[0]]
        self.cuts = [] if self.path in self.broke else [len(self.data) // 2]
        self.broke.add(self.path)
        super().do_GET()

    @classmethod
    def lines(cls, name, data):
        """Puts a file there. The answer is the two lines for send-files.sh and pod.sh."""
        cls.shelf[f"/{name}"] = data
        return f"http://{socket.gethostbyname(socket.gethostname())}:5432/{name}?signature=very-secret\n{hashlib.sha256(data).hexdigest()}\n"


def copying():
    """move/pod.sh: takes a database, fetches that copy over a link like one from far away, puts it into a new one, and opens the door for this computer."""
    def pod(*command, give=None, fine=True):
        return run("bash", COPY / "move/pod.sh", *command, give=give or "", fine=fine, limit=700)

    def sql(database, text):
        return k("-n", "trial", "exec", "-i", "postgres", "--", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-qAt", "-d", database, give=text).strip()

    sql("postgres", "create database far;\ncreate database near;\n")
    sql("far", "create table people (id bigserial primary key, name text);\ninsert into people (name) select md5(i::text) from generate_series(1, 200000) i;\n")
    check("copying", "ready" in pod("start", "postgres.trial.svc"), "the pod runs")
    check("copying", pod("start", "postgres.trial.svc", fine=False).returncode == 2, "it is not made twice")
    pod("save", "list", give="people /work/old /work/new OTHER_SORTING=yes\n")
    pod("save", "old", give="postgres://postgres:test-only@postgres.trial.svc/far\n")
    pod("save", "new", give="postgres://postgres:test-only@postgres.trial.svc/near\n")
    check("copying", "All 1 databases are taken" in pod("run", "/move/all.sh", "take", "/work/list", "/work/there"), "the old side takes it")
    tar = subprocess.run(["kubectl", "-n", "move", "exec", "copy", "-c", "postgres", "--", "tar", "-C", "/work/there/people", "-cf", "-", "."], capture_output=True, check=True, timeout=120).stdout
    done = pod("fetch", "copies/people", give=Shelf.lines("people.tar", tar), fine=False)
    check("copying", done.returncode == 0 and "the connection broke" in done.stderr, f"the pod fetches {len(tar) // 1000} kB itself, and goes on after a broken connection {'' if done.returncode == 0 else done.stderr[-500:]}")
    check("copying", "secret" not in done.stdout + done.stderr + k("-n", "move", "logs", "copy", "--all-containers"), "the link is in no log")
    done = pod("run", "env", "SOME=yes", "/move/all.sh", "put", "/work/list", "/work/copies", fine=False)
    check("copying", done.returncode == 0 and "All 1 databases are copied and proven" in done.stdout, f"the new side puts it in and proves it {'' if done.returncode == 0 else done.stdout[-900:] + done.stderr[-500:]}")
    check("copying", sql("near", "select count(*), max(id) from people;") == "200000|200000", "all 200,000 rows are in the new database")
    door = subprocess.Popen(["bash", str(COPY / "move/pod.sh"), "door"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # pylint: disable=consider-using-with
    door.stdout.readline()
    with socket.create_connection(("127.0.0.1", 15432), timeout=20) as line:
        line.sendall(struct.pack("!ii", 8, 80877103))            # "do you speak TLS?" Postgres answers S or N
        answer = line.recv(1)
    door.terminate()
    check("copying", answer in (b"S", b"N"), f"through the door the new database answers ({answer!r})")
    outside = pod("run", "timeout", "5", "bash", "-c", f"exec 3<>/dev/tcp/{socket.gethostbyname(socket.gethostname())}/8080", fine=False)
    check("copying", outside.returncode != 0, "it reaches nothing else in our network")
    pod("away")
    check("copying", k("get", "namespace", "move", fine=False).returncode != 0, "nothing is left of it")


def moves():
    """The day an app moves, step by step as in FINAL-DEPLOYMENT.md, with by_hand.py and send-files.sh. Then the way back, and starting again."""
    sys.path.insert(0, str(COPY / "deploys"))
    import by_hand  # pylint: disable=import-outside-toplevel
    run("git", "clone", "-q", SERVER, WORK / "by-hand")
    world = by_hand.rr.World(WORK / "by-hand", None)

    def rows(question):
        return k("-n", "trial", "exec", "postgres", "--", "psql", "-U", "postgres", "-qAt", "-d", "moves", "-c", question).strip()

    def servers():
        return [p for p in get("-n", "moves", "pod", "-l", "app.kubernetes.io/component in (server,worker,renderer)")["items"] if not p["metadata"].get("deletionTimestamp")]

    def becomes(what, test, limit=240):
        begun = time.time()
        while not test():
            if time.time() - begun > limit:
                raise RuntimeError(f"not within {limit} s: {what}")
            time.sleep(2)
        check("moves", True, f"{what} after {time.time() - begun:.0f} s")

    def up():
        found = servers()
        return {p["metadata"]["labels"]["app.kubernetes.io/component"] for p in found} == {"server", "worker", "renderer"} and all(
            c["type"] != "Ready" or c["status"] == "True" for p in found for c in p["status"]["conditions"])

    def press(action):
        with LOCK:
            check("moves", by_hand.switch(world, ["moves"], action) == ["moves"], f"by_hand.py {action}")

    release("moves", 1)

    def send(files, link=False):
        folder = WORK / f"old-{len(files)}"
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)
        if link:
            tar = subprocess.run(["tar", "-C", folder, "-cf", "-", "."], capture_output=True, check=True).stdout
            lines = Shelf.lines("moves.tar", tar)
            wrong = run("bash", COPY / "move/send-files.sh", "moves", give=lines.split("\n", 1)[0] + "\n" + "0" * 64 + "\n", env={"LINK": "yes"}, fine=False, limit=600)
            check("moves", wrong.returncode == 1 and "SHA-256 is another one" in wrong.stderr, "other bytes than expected: the pod keeps nothing and goes on waiting")
            done = run("bash", COPY / "move/send-files.sh", "moves", give=lines, env={"LINK": "yes"}, fine=False, limit=600)
            check("moves", "secret" not in done.stdout + done.stderr, "the link is not printed")
        else:
            done = run("bash", "-c", f"tar -C {folder} -cf - . | bash {COPY}/move/send-files.sh moves", fine=False, limit=600)
        return done.returncode, done.stdout + done.stderr

    code, text = send({"first.txt": "2020-01-01 10:00:00+00\nno time at all\n"})
    check("moves", code != 0 and "FAILED" in text, "damaged old files: move-data says no")
    check("moves", rows("select count(*) from migrations") == "1" and rows("select count(*) from visits") == "0", "migrate has run, and no half of the old data stayed")
    check("moves", not servers(), "nothing else of the app runs")
    press("again")
    code, text = send({"first.txt": "2020-01-01 10:00:00+00\n2020-01-02 10:00:00+00\n", "more/second.txt": "2020-01-03 10:00:00+00\n"}, link=True)
    check("moves", code == 0 and "ITS DATA IS IN PLACE" in text, f"the pod fetched the old files over a link, and they are in the new database {'' if code == 0 else text[-600:]}")
    check("moves", rows("select count(*) from visits where at < '2021-01-01'") == "3" and not servers(), "all 3 old visits are there, and the app is still off")
    press("start")
    becomes("server and workers run", up)
    check("moves", rows("select count(*) from visits where at < '2021-01-01'") == "3", "move-data did not run again")
    press("pause")
    becomes("the way back: nothing of the app runs", lambda: not servers())
    time.sleep(20)
    check("moves", not servers(), "and it stays off")
    press("start")
    becomes("started again", up)


def one(scenario):
    try:
        scenario()
        finished.append(scenario.__name__)
    except Exception as problem:  # pylint: disable=broad-except
        check(scenario.__name__, False, f"stopped: {type(problem).__name__} {problem}")


def main():
    prepare()
    install()
    wanted = os.environ.get("ONLY", "").split() or (*APPS, "copying")
    threading.Thread(target=http.server.ThreadingHTTPServer(("", 5432), Shelf).serve_forever, daemon=True).start()
    threads = [threading.Thread(target=one, args=(s,)) for s in (good, never, crash, errors, migrate, alone, moves, copying) if s.__name__ in wanted]
    for thread in threads:
        thread.start()
    end = time.monotonic() + 1260
    for thread in threads:
        thread.join(max(0, end - time.monotonic()))
    if sorted(finished) != sorted(wanted):                         # counted, so that a part that died silently is noticed too
        check("all", False, f"only these came to their end within 21 minutes: {finished}")
    print("\nMost memory in use, MiB: " + ", ".join(f"{name} {used}" for name, used in sorted(memory.items())))
    if failures:
        for app in {f.split(":")[0] for f in failures} & set(APPS):
            print(f"--- {app}\n" + k("-n", app, "get", "pod,job", fine=False).stdout
                  + k("-n", "argocd", "get", "application", app, "-o", "jsonpath={.status.sync.status} {.status.health} {.status.operationState.phase} {.status.operationState.message}", fine=False).stdout)
        print(k("-n", "argocd", "logs", "deploy/argocd-notifications-controller", "--tail=15", fine=False).stdout[-3000:])
        print(k("-n", "argocd", "logs", "deploy/argocd-applicationset-controller", "--tail=8", fine=False).stdout[-2500:])
    print(f"\n{'FAILED: ' + '; '.join(failures) if failures else 'ALL GOOD'}", flush=True)
    os._exit(1 if failures else 0)


if __name__ == "__main__":
    main()
