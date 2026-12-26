#!/usr/bin/env python3
"""Proves with the sample app what the chart promises. Needs a running trial cluster (up.sh), Docker and Python 3.

  tests/cluster/test.py build                 the images of the sample app
  tests/cluster/test.py GROUP [GROUP...]      first, network, update, broken, two, drain, killed, more, practice
  tests/cluster/test.py project APP FOLDER    a real backend: its image from FOLDER, with the values in tests/cluster/projects/
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
C = os.environ.get("CLUSTER", "silicon-infra-chart")
OUT = ROOT / ".test-output/chart"
HOST = "backend.sample.teamofsilicons.com"
results = []

LOAD = """
import http from 'k6/http'; import { Counter } from 'k6/metrics';
const lost = new Counter('lost'), pods = {};
export const options = { insecureSkipTLSVerify: true, scenarios: { all: { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', duration: 'SECONDSs',
  preAllocatedVUs: 60, maxVUs: 300, gracefulStop: '15s' } } };
export default function () {
  const dice = Math.random(); let answer;
  if (PATH) answer = http.get('https://HOST' + PATH, { timeout: '10s' });
  else if (dice < 0.05) answer = http.get('https://HOST/slow?ms=3000', { timeout: '10s' });
  else if (dice < 0.10) answer = http.post('https://HOST/visits', null, { timeout: '10s' });
  else answer = http.get('https://HOST/', { timeout: '10s' });
  if (answer.status !== 200) { lost.add(1); if (__ITER % 5 === 0) console.error(`${new Date().toISOString()} ${answer.status} ${answer.error}`); }
}
export function handleSummary(data) { const m = data.metrics; return { stdout: '\\nSUMMARY ' + JSON.stringify({ requests: m.http_reqs ? m.http_reqs.values.count : 0,
  lost: m.lost ? m.lost.values.count : 0, not_sent: m.dropped_iterations ? m.dropped_iterations.values.count : 0,
  middle_ms: Math.round(m.http_req_duration.values.med), slowest_ms: Math.round(m.http_req_duration.values.max) }) + '\\n' }; }
"""


def sh(*command, limit=120, check=True, text=None):
    done = subprocess.run([str(c) for c in command], input=text, capture_output=True, text=True, timeout=limit, cwd=ROOT)
    if check and done.returncode:
        raise RuntimeError(f"{' '.join(map(str, command))[:200]}\n{done.stdout[-1500:]}{done.stderr[-1500:]}")
    return done


def kube(*command, **more):
    return sh("docker", "exec", "-i", f"{C}-server", "kubectl", *command, **more).stdout


def get(*command):
    return json.loads(kube("get", *command, "-o", "json"))


def add(*options, app="sample", version=1, limit=240, check=True, pod="sample-app/deploy/pod.yaml", settings=None):
    settings = settings or OUT / "settings.yaml"
    options = ("--set", "platform.loadBalancers={public}", *options)     # like production: only practice copies are on the inner one
    return sh("tests/cluster/add.sh", "--settings", settings, "--worker", f"renderer={C}-sample:1", *options, app, f"{C}-sample:{version}", pod, limit=limit, check=check)


def pods(component="server", app="sample"):
    """The pods that are not already stopping."""
    found = get("-n", app, "pods", "-l", f"app.kubernetes.io/component={component}")["items"]
    return [p for p in found if not p["metadata"].get("deletionTimestamp")]


def ready(pod):
    return any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", []))


def names(found):
    return sorted(p["metadata"]["name"] for p in found)


def until(what, test, limit):
    start = time.time()
    while time.time() - start < limit:
        value = test()
        if value:
            return time.time() - start
        time.sleep(1)
    raise RuntimeError(f"not within {limit} seconds: {what}")


def settled(copies, limit=90):
    """Exactly this many copies, all ready, and the old ones are gone."""
    def look():
        every = get("-n", "sample", "pods", "-l", "app.kubernetes.io/component=server")["items"]
        return len(every) == copies and all(ready(p) for p in every)
    return until(f"{copies} copies", look, limit)


class Load:
    """Constant requests through the load balancer, from outside the cluster."""

    def __init__(self, seconds, rate=100, path="", host=HOST):
        address = sh("docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", f"{C}-server").stdout.strip()
        script = LOAD.replace("RATE", str(rate)).replace("SECONDS", str(seconds)).replace("PATH", json.dumps(path)).replace("HOST", host)
        self.end, self.log = time.time() + seconds, open(OUT / "load.txt", "w+")
        self.program = subprocess.Popen(["docker", "run", "--rm", "-i", "--name", f"{C}-load", "--network", f"{C}-net", "--add-host", f"{host}:{address}",
                                         "grafana/k6:latest", "run", "--quiet", "-"], stdin=subprocess.PIPE, stdout=self.log, stderr=subprocess.STDOUT, text=True)
        self.program.stdin.write(script)
        self.program.stdin.close()
        time.sleep(4)

    def finish(self):
        self.in_time = time.time() < self.end     # was the change over before the requests ended?
        self.program.wait(max(0, self.end - time.time()) + 60)
        self.log.seek(0)
        said = self.log.read()
        match = re.search(r"SUMMARY (\{.*\})", said)
        if not match:
            raise RuntimeError("the load gave no result: " + said[-1500:])
        answer = json.loads(match[1])
        if answer["lost"]:
            answer["examples"] = re.findall(r'msg="([^"]+)"', said)[:4]
        return answer


def proved(what, good, **numbers):
    results.append({"test": what, "good": bool(good), **numbers})
    print(("ok   " if good else "FAILED ") + what + " " + json.dumps(numbers, ensure_ascii=False), flush=True)
    if not good:
        state = look_around()
        print(state, flush=True)
        if os.environ.get("GITHUB_ACTIONS"):      # a short note, readable without the whole log
            note = f"{what} {json.dumps(numbers, ensure_ascii=False)[:700]}\n{state[-700:]}"
            print("::error::" + note.replace("%", "%25").replace("\n", "%0A"), flush=True)


def look_around():
    """What the cluster says about what isn't running."""
    try:
        bad = [line for line in kube("get", "pods", "-A", "-o", "wide", "--no-headers", check=False).splitlines() if not re.search(r"(\d+)/\1 +Running|Completed", line)]
        logs = [said for line in bad[:3] for said in kube("-n", line.split()[0], "logs", line.split()[1], "--tail=10", check=False).strip().splitlines()]
        events = kube("get", "events", "-A", "--field-selector=type=Warning", "--sort-by=.lastTimestamp", "--no-headers", check=False).splitlines()[-4:]
        return "\n".join(re.sub(r" {2,}", " ", line)[:300] for line in bad[:4] + events + logs)
    except (RuntimeError, subprocess.TimeoutExpired) as problem:
        return str(problem)[:300]


def moment(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def connect(namespace, pod, address):
    return sh("docker", "exec", f"{C}-server", "kubectl", "-n", namespace, "exec", pod, "--", "/server", "connect", address, check=False, limit=30).returncode == 0


# ---------------------------------------------------------------- the tests

def build():
    start = time.time()
    sh("docker", "build", "-q", "--provenance=false", "-t", f"{C}-sample:1", "sample-app", limit=900)
    sh("docker", "build", "-q", "--provenance=false", "--label", "release=2", "-t", f"{C}-sample:2", "sample-app", limit=300)
    size = int(sh("docker", "image", "inspect", "-f", "{{.Size}}", f"{C}-sample:1").stdout) // 1_000_000
    proved("the images of the sample app are built", True, seconds=round(time.time() - start), size_mb=size)


def first():
    kube("delete", "namespace", "sample", "--ignore-not-found", limit=90)
    start = time.time()
    add()
    seconds = round(time.time() - start)
    job, server = get("-n", "sample", "job", "sample-migrate"), pods()
    done, created = moment(job["status"]["completionTime"]), min(moment(p["metadata"]["creationTimestamp"]) for p in server)
    inputs = [moment(o["metadata"]["creationTimestamp"]) for kind in ("configmap", "externalsecret", "serviceaccount") for o in get("-n", "sample", kind)["items"] if o["metadata"]["name"].startswith("sample")]
    proved("first installation: settings and secrets, then migrate, then the first copy", job["status"].get("succeeded") == 1 and max(inputs) <= moment(job["metadata"]["creationTimestamp"]) and done <= created,
           migrate_done=job["status"]["completionTime"], first_copy=str(created), copies=len(server), installed_in_seconds=seconds)
    secret = [s["metadata"]["name"] for s in get("-n", "sample", "secret")["items"] if s["metadata"]["name"].startswith("sample")]
    proved("the operator made both secrets from the store", len(secret) == 2, names=sorted(secret))
    me = json.loads(ask("/whoami"))
    proved("user and group 65532, no rights, seccomp on", (me["user"].split()[0], me["group"].split()[0], me["rights"], me["no_new_rights"], me["seccomp"]) == ("65532", "65532", "0" * 16, "1", "2"),
           user=me["user"], group=me["group"], rights=me["rights"])
    proved("the disk is read-only, only /tmp can be written, no Kubernetes token", "Read-only" in me["write_/file"] and me["write_/tmp/file"] == "written" and not me["service_account_token"],
           disk=me["write_/file"], tmp=me["write_/tmp/file"])
    proved("the server has its secret but not the one of migrate", "DATABASE_URL" in me["setting_names"] and "SAMPLE_MIGRATOR_DATABASE_URL" not in me["setting_names"])
    kube("-n", "sample", "create", "job", "--from=cronjob/sample-cleanup", "cleanup-now")
    kube("-n", "sample", "wait", "--for=condition=complete", "job/cleanup-now", "--timeout=60s", limit=70)
    proved("the timed job runs", True)


def ask(path, HOST=HOST):
    address = sh("docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", f"{C}-server").stdout.strip()
    code = f"import urllib.request,ssl;print(urllib.request.urlopen('https://{HOST}{path}',context=ssl._create_unverified_context(),timeout=10).read().decode())"
    return sh("docker", "run", "--rm", "--network", f"{C}-net", "--add-host", f"{HOST}:{address}", f"{C}-tools", "python", "-c", code).stdout


def stranger():
    """A pod without any rules, in another namespace, on a server where backends run."""
    image = pods()[0]["spec"]["containers"][0]["image"]
    kube("create", "namespace", "stranger", check=False)
    kube("apply", "-f", "-", text=json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "stranger", "namespace": "stranger"},
         "spec": {"nodeName": "a", "containers": [{"name": "it", "image": image, "command": ["/server", "render"]}]}}))
    kube("-n", "stranger", "wait", "--for=condition=Ready", "pod/stranger", "--timeout=60s", limit=70)


def ways(expected):
    """(from namespace, pod, address, should it work?)"""
    said = {}
    for label, namespace, pod, address, wanted in expected:
        said[label] = (connect(namespace, pod, address), wanted)
    wrong = [label for label, (is_open, wanted) in said.items() if is_open != wanted]
    return not wrong, {"open": [k for k, v in said.items() if v[0]], "closed": [k for k, v in said.items() if not v[0]], **({"wrong": wrong} if wrong else {})}


def network():
    stranger()
    server, renderer = pods()[0]["metadata"]["name"], pods("renderer")[0]["metadata"]["name"]
    good, numbers = ways([
        ("own server -> reachable worker", "sample", server, "sample-renderer:8080", True),
        ("own server -> database", "sample", server, "postgres.trial:5432", True),
        ("own server -> internet", "sample", server, "1.1.1.1:443", True),
        ("other namespace -> reachable worker", "stranger", "stranger", "sample-renderer.sample:8080", False),
        ("other namespace -> server", "stranger", "stranger", "sample.sample:8080", False),
        ("other namespace -> database (no rules there, so the test itself works)", "stranger", "stranger", "postgres.trial:5432", True),
        ("worker with internet: false -> internet", "sample", renderer, "1.1.1.1:443", False),
        ("worker with internet: false -> database", "sample", renderer, "postgres.trial:5432", False),
        ("worker with internet: false -> own server", "sample", renderer, "sample:8080", False),
    ])
    proved("network rules", good, **numbers)


def update():
    settled(1)
    before, load = names(pods()), Load(60)
    start = time.time()
    add(version=2)
    seconds = round(time.time() - start)
    settled(1)
    answer = load.finish()
    proved("one copy: an update to a new image loses no request", answer["lost"] == 0 and load.in_time and names(pods()) != before, update_seconds=seconds, **answer)
    before, settings = names(pods()), [v["configMapRef"]["name"] for v in pods()[0]["spec"]["containers"][0]["envFrom"]]
    add("--set", "settings.SAMPLE_GREETING=changed", version=2)
    settled(1)
    after = [v["configMapRef"]["name"] for v in pods()[0]["spec"]["containers"][0]["envFrom"]]
    proved("a changed setting starts a new copy", names(pods()) != before and json.loads(ask("/"))["greeting"] == "changed", settings_before=settings[0], settings_after=after[0])


def broken():
    add(version=1)
    settled(1)
    for what, seconds, options in (
        ("a version that never gets ready", 70, ["--set", "settings.SAMPLE_BREAK=ready", "--set", "progressDeadlineSeconds=30", "--timeout", "45"]),
        ("a version that crashes when it starts", 70, ["--set", "server.command={/server,nonsense}", "--set", "progressDeadlineSeconds=30", "--timeout", "45"]),
        ("a migrate that fails", 40, ["--set", "settings.SAMPLE_BREAK=migrate", "--set", "migrate.retries=0", "--timeout", "60"]),
    ):
        before, load = names(p for p in pods() if ready(p)), Load(seconds)
        start = time.time()
        done = add(*options, version=2, check=False)
        took = round(time.time() - start)
        state = {c["type"]: c.get("reason") for c in get("-n", "sample", "deployment", "sample")["status"]["conditions"]}
        still = names(p for p in pods() if ready(p))
        answer = load.finish()
        numbers = {"told_after_seconds": took, "restarts": [p["status"].get("containerStatuses", [{}])[0].get("restartCount") for p in pods() if not ready(p)], **answer}
        if "migrate" in what:
            job = get("-n", "sample", "job", "sample-migrate")["status"]
            good = job.get("failed") == 1 and len(pods()) == 1
        else:
            good = state["Progressing"] == "ProgressDeadlineExceeded"
            numbers["deployment_says"] = state["Progressing"]
        proved(f"{what}: reported as failed, the old copy keeps working", done.returncode != 0 and good and before == still and answer["lost"] == 0, **numbers)
        add(version=1)
        settled(1)


def two():
    add("--set", "server.scale.min=2", version=1)
    settled(2)
    where = sorted(p["spec"]["nodeName"] for p in pods())
    proved("two copies run on two servers", where == ["a", "b"], servers=where)
    load = Load(80)
    start = time.time()
    add("--set", "server.scale.min=2", version=2)
    seconds = round(time.time() - start)
    settled(2)
    answer = load.finish()
    where = sorted(p["spec"]["nodeName"] for p in pods())
    proved("two copies: an update loses no request", answer["lost"] == 0 and load.in_time and where == ["a", "b"], update_seconds=seconds, servers=where, **answer)


def drain():
    """Empties a server on purpose, as AWS does before it replaces one."""
    for copies in (2, 1):
        add("--set", f"server.scale.min={copies}", "--set", "server.scale.max=2" if copies == 2 else "server.scale.max=1", version=2)
        settled(copies, 120)
        node = pods()[0]["spec"]["nodeName"]
        there = [p["metadata"]["name"] for p in get("-n", "sample", "pods", f"--field-selector=spec.nodeName={node}")["items"]]
        load = Load(60)
        start = time.time()
        kube("drain", node, "--ignore-daemonsets", "--delete-emptydir-data", "--force", "--timeout=50s", limit=60)
        seconds = round(time.time() - start)
        until("the copies run elsewhere", lambda: len([p for p in pods() if ready(p)]) == copies, 60)
        answer = load.finish()
        kube("uncordon", node)
        what = "two copies: emptying a server loses no request" if copies == 2 else "one copy: emptying a server isn't blocked (requests are lost until the new copy is ready)"
        proved(what, (answer["lost"] == 0 or copies == 1) and load.in_time, drained_in_seconds=seconds, pods_there=len(there), **answer)


def killed():
    """A server dies without a word. How long until its pods run elsewhere?"""
    add("--set", "server.scale.min=2", version=2)
    settled(2, 120)
    kube("-n", "sample", "rollout", "restart", "deployment", "sample-worker", "sample-renderer")
    kube("-n", "sample", "rollout", "status", "deployment", "sample-worker", "--timeout=60s", limit=70)
    kube("-n", "sample", "rollout", "status", "deployment", "sample-renderer", "--timeout=60s", limit=70)
    node = pods("worker")[0]["spec"]["nodeName"]
    lost_pods = {p["metadata"]["name"] for c in ("server", "worker", "renderer") for p in pods(c) if p["spec"]["nodeName"] == node}
    load = Load(150, rate=50)
    sh("docker", "stop", "-t", "1", f"{C}-{node}")
    start, marks = time.time(), {}

    def look():
        if "noticed" not in marks and not ready(get("node", node)):
            marks["noticed"] = round(time.time() - start)
        for component in ("worker", "server"):
            alive = [p for p in pods(component) if p["spec"].get("nodeName") != node and ready(p)]
            if component not in marks and len(alive) == (2 if component == "server" else 1):
                marks[component] = round(time.time() - start)
        return len(marks) == 3
    try:
        until("everything runs elsewhere", look, 180)
        good = True
    except RuntimeError:
        good = False
    answer = load.finish()
    sh("docker", "start", f"{C}-{node}")
    until("the server is back", lambda: ready(get("node", node)), 90)
    proved("a dead server: its pods start elsewhere by themselves", good, pods_there=len(lost_pods), seconds_until_noticed=marks.get("noticed"),
           seconds_until_worker_runs=marks.get("worker"), seconds_until_two_copies_again=marks.get("server"), **answer)


def more():
    add(version=2)
    settled(1, 120)
    load = Load(100, rate=60, path="/burn?ms=15")
    start, seen = time.time(), {}

    def look():
        count = len([p for p in pods() if ready(p)])
        seen.setdefault(count, round(time.time() - start))
        return count >= 3
    try:
        until("more copies", look, 95)
    except RuntimeError:
        pass
    status = get("-n", "sample", "hpa", "sample")["status"]
    answer = load.finish()
    proved("load starts more copies", max(seen) >= 2 and answer["lost"] == 0, copies_after_seconds=seen, wanted=status.get("desiredReplicas"), **answer)


def practice():
    """Two practice copies next to the real sample app: they reach each other and their own data, and nothing real."""
    text = (ROOT / "sample-app/deploy/pod.yaml").read_text()
    without_files = re.sub(r"  files:\n(    .*\n)+", "  files: []\n", text)
    for app, pod in (("practice", text), ("friend", without_files)):
        (OUT / f"{app}.yaml").write_text("env:\n  SAMPLE_GREETING: a practice copy\n")
        (OUT / f"{app}-pod.yaml").write_text(pod.replace("name: sample\n", f"name: {app}\n").replace("backend.sample.", f"backend.{app}."))
    for node in ("a", "b"):    # stands for the program on every server that gives a pod its AWS rights
        sh("docker", "rm", "-f", f"{C}-rights-{node}", check=False)
        sh("docker", "run", "-d", "--name", f"{C}-rights-{node}", "--network", f"container:{C}-{node}", "--cap-add", "NET_ADMIN", f"{C}-tools", "sh", "-c",
           "ip addr add 169.254.170.23/32 dev lo; exec python -m http.server 80 --bind 169.254.170.23 -d /tmp")
    start = time.time()
    add("--practice", app="practice", pod=OUT / "practice-pod.yaml", settings=OUT / "practice.yaml")
    add("--practice", app="friend", pod=OUT / "friend-pod.yaml", settings=OUT / "friend.yaml")
    pod = pods(app="practice")[0]
    everything = [o["kind"] + " " + o["metadata"]["name"] for kind in ("deployment", "cronjob", "job", "ingress") for o in get("-n", "practice", kind)["items"]]
    proved("a practice copy: migrate runs, no workers, no timed jobs, only the inner load balancer", sorted(everything) == ["Deployment practice", "Ingress practice-internal", "Job practice-migrate"]
           and get("-n", "practice", "job", "practice-migrate")["status"].get("succeeded") == 1, found=everything, seconds=round(time.time() - start))
    keys = [d["remoteRef"]["key"] for o in get("-n", "practice", "externalsecret")["items"] for d in o["spec"]["data"]]
    proved("a practice copy reads only practice secrets, with AWS rights of its own", all(k.startswith("/silicon/practice/practice/") for k in keys) and pod["spec"]["serviceAccountName"] == "practice-practice", keys=keys)
    name, friend = pod["metadata"]["name"], pods(app="friend")[0]["metadata"]["name"]
    real_pod = pods()[0]["status"]["podIP"]
    time.sleep(3)
    good, numbers = ways([
        ("practice -> database", "practice", name, "postgres.trial:5432", True),
        ("practice -> its bucket's address", "practice", name, "s3.trial:9090", True),
        ("practice with files -> its AWS rights", "practice", name, "169.254.170.23:80", True),
        ("practice without files -> AWS rights", "friend", friend, "169.254.170.23:80", False),
        ("practice without files -> S3", "friend", friend, "s3.trial:9090", False),
        ("practice -> other practice copy, through the inner load balancer", "practice", name, "https://backend.friend.teamofsilicons.com/whoami", True),
        ("practice -> other practice copy, directly", "practice", name, "friend.friend:8080", False),
        ("practice -> real app, through the inner load balancer", "practice", name, "https://backend.sample.teamofsilicons.com/whoami", False),
        ("practice -> real app, by name", "practice", name, "sample.sample:8080", False),
        ("practice -> real app, by address", "practice", name, f"{real_pod}:8080", False),
        ("practice -> real app's worker", "practice", name, "sample-renderer.sample:8080", False),
        ("practice -> internet", "practice", name, "1.1.1.1:443", False),
        ("practice -> internet on port 80", "practice", name, "1.1.1.1:80", False),
        ("practice -> Kubernetes", "practice", name, "10.43.0.1:443", False),
        ("practice -> the server's own AWS rights", "practice", name, "169.254.169.254:80", False),
        ("real app -> internet (the test itself works)", "sample", pods()[0]["metadata"]["name"], "1.1.1.1:443", True),
        ("real app -> practice copy", "sample", pods()[0]["metadata"]["name"], "practice.practice:8080", False),
    ])
    proved("a practice copy has no way to anything real", good, **numbers)


def project(app, folder):
    """A real backend: starts it as the real thing and as a practice copy, and updates it under constant requests."""
    folder, values = Path(folder).resolve(), ROOT / "tests/cluster/projects"
    start = time.time()
    dockerfile = next(f for f in ("Dockerfile", "deploy/Dockerfile", "backend/Dockerfile") if (folder / f).exists())
    for version in ("1", "2"):
        sh("docker", "build", "-q", "--provenance=false", "--label", f"release={version}", "-f", folder / dockerfile, "-t", f"{C}-{app}:{version}", folder, limit=1500)
    size = int(sh("docker", "image", "inspect", "-f", "{{.Size}}", f"{C}-{app}:1").stdout) // 1_000_000
    proved(f"{app}: the image is built", True, seconds=round(time.time() - start), size_mb=size)
    given = [x for kind, name in (("--settings", f"{app}.settings.yaml"), ("--secrets", f"{app}.secrets")) if (values / name).exists() for x in (kind, values / name)]
    host = json.loads(sh("docker", "run", "--rm", "-v", f"{folder}/deploy:/d:ro", f"{C}-tools", "python", "-c",
                         "import json, yaml; print(json.dumps(yaml.safe_load(open('/d/pod.yaml'))['host']))").stdout)

    def put(version, *options):
        began = time.time()
        sh("tests/cluster/add.sh", *given, "--timeout", "240", *options, app, f"{C}-{app}:{version}", folder / "deploy/pod.yaml", limit=300)
        return round(time.time() - began)
    seconds = put(1, "--practice")
    kinds = sorted(o["kind"] + " " + o["metadata"]["name"] for kind in ("deployment", "job", "ingress") for o in get("-n", app, kind)["items"])
    keys = {d["remoteRef"]["key"] for o in get("-n", app, "externalsecret")["items"] for d in o["spec"]["data"]}
    proved(f"{app}: runs as a practice copy", all(k.startswith(f"/silicon/practice/{app}/") for k in keys), seconds=seconds, has=kinds, secrets=len(keys))
    kube("delete", "namespace", app, limit=90)
    seconds = put(1)
    proved(f"{app}: runs, and answers through the load balancer", ask("/healthz", host) is not None and ask("/readyz", host) is not None, seconds=seconds)
    load = Load(75, rate=50, path="/readyz", host=host)
    seconds = put(2)
    answer = load.finish()
    proved(f"{app}: an update loses no request", answer["lost"] == 0 and load.in_time, update_seconds=seconds, **answer)
    used = kube("top", "pods", "-n", app, "--no-headers", check=False).split()
    proved(f"{app}: processor and memory at rest", True, used=used[1:3])


def main():
    wanted = sys.argv[1:]
    groups = {f.__name__: f for f in (build, first, network, update, broken, two, drain, killed, more, practice)}
    if wanted[:1] == ["project"] and len(wanted) == 3:
        app, folder = wanted[1:]
        groups, wanted = {app: lambda: project(app, folder)}, [app]
    if not wanted or any(g not in groups for g in wanted):
        sys.exit(__doc__)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "settings.yaml").write_text("env:\n  SAMPLE_GREETING: hello\n")
    failed = 0
    for group in wanted:
        count, start = len(results), time.time()
        try:
            groups[group]()
        except (RuntimeError, subprocess.TimeoutExpired, KeyError, IndexError) as problem:
            proved(f"{group}: stopped", False, why=str(problem)[-600:])
        if len(results) == count:
            proved(f"{group}: gave no result", False)
        print(f"     ({group}: {time.time() - start:.0f} s)", flush=True)
        failed += sum(not r["good"] for r in results[count:])
        (OUT / f"cluster-{group}.json").write_text(json.dumps(results[count:], indent=1, ensure_ascii=False))
    print(f"CLUSTER TESTS: {len(results) - failed} of {len(results)} good")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
