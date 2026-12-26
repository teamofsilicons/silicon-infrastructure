#!/usr/bin/env python3
"""Checks our own rules in what the chart made. kubeconform only knows whether Kubernetes would accept it."""
import re
import sys
from pathlib import Path

import yaml

folder, failed, passed = Path(sys.argv[1]), [], 0
STOP_FIRST = {"calls", "ring"}   # programs that must never run twice


ADDRESSES = yaml.safe_load(Path("chart/backend/files/addresses.yaml").read_text())
MOVED = {**ADDRESSES, "SILICON_TING_URL": "https://moved.example.com"}
NO_TING = {**ADDRESSES, "SILICON_TING_BACKEND_URL": "https://ting.invalid"}   # a practice copy never tells the real Ting anything


def rule(case, text, good):
    global passed
    if good:
        passed += 1
    else:
        failed.append(f"FAILED {case}: {text}")


def pods(objects):
    """(object, pod template) of everything that starts pods."""
    for item in objects:
        if item["kind"] in ("Deployment", "Job"):
            yield item, item["spec"]["template"]
        elif item["kind"] == "CronJob":
            yield item, item["spec"]["jobTemplate"]["spec"]["template"]


def secrets_of(template):
    return {(e["name"], e["valueFrom"]["secretKeyRef"]["name"], e["valueFrom"]["secretKeyRef"]["key"])
            for e in template["spec"]["containers"][0].get("env", []) if "secretKeyRef" in e.get("valueFrom", {})}


def wave(item):
    return item["metadata"]["annotations"].get("argocd.argoproj.io/sync-wave")


def ours(item):
    """Everything except the parts of the job that watches a release. That job has its own tests."""
    return item and item["metadata"].get("labels", {}).get("app.kubernetes.io/component") != "watch"


cases = {file.stem: [d for d in yaml.safe_load_all(file.read_text()) if ours(d)] for file in sorted(folder.glob("*.yaml"))}
for case, objects in cases.items():
    by = {(o["kind"], o["metadata"]["name"]): o for o in objects}
    app = next(o["metadata"]["labels"]["app.kubernetes.io/name"] for o in objects if o["kind"] == "ServiceAccount")
    practice = case == "practice"
    rule(case, "no object twice", len(by) == len(objects))
    for item, template in pods(objects):
        name, spec = f"{item['kind']} {item['metadata']['name']}", template["spec"]
        box = spec["containers"][0]
        rule(case, f"{name}: not root", (spec["securityContext"]["runAsUser"], spec["securityContext"]["runAsGroup"], spec["securityContext"]["runAsNonRoot"]) == (65532, 65532, True))
        rule(case, f"{name}: seccomp", spec["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"})
        rule(case, f"{name}: read-only and no rights", box["securityContext"] == {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}})
        rule(case, f"{name}: no token", spec["automountServiceAccountToken"] is False and spec["enableServiceLinks"] is False)
        rule(case, f"{name}: /tmp has a limit", spec["volumes"][0]["emptyDir"]["sizeLimit"] and {"name": "tmp", "mountPath": "/tmp"} in box["volumeMounts"])
        rule(case, f"{name}: by digest", "@sha256:" in box["image"])
        if template["metadata"]["labels"]["app.kubernetes.io/component"] == "valkey":     # has rules of its own below
            continue
        wait = box.get("lifecycle", {}).get("preStop", {}).get("sleep", {}).get("seconds", 0)
        rule(case, f"{name}: enough time to stop", spec["terminationGracePeriodSeconds"] >= wait + 10)
        rule(case, f"{name}: has Amazon's certificates", {"name": "rds", "mountPath": "/certificates", "readOnly": True} in box["volumeMounts"])
        for spread in spec.get("topologySpreadConstraints", []):
            rule(case, f"{name}: is spread among its own copies", spread["labelSelector"]["matchLabels"].items() <= template["metadata"]["labels"].items()
                 and spread["labelSelector"]["matchLabels"]["app.kubernetes.io/component"])
        if item["kind"] == "Deployment" and case == "paused":
            rule(case, f"{name}: 0 copies", item["spec"]["replicas"] == 0)
        elif item["kind"] == "Deployment":
            rule(case, f"{name}: no replicas", "replicas" not in item["spec"])
            alone = item["metadata"]["name"] in STOP_FIRST
            rule(case, f"{name}: update", item["spec"]["strategy"] == ({"type": "Recreate"} if alone else {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}})
                 and item["spec"]["progressDeadlineSeconds"] == 300)
            rule(case, f"{name}: never two at once", not alone or by[("HorizontalPodAutoscaler", item["metadata"]["name"])]["spec"]["maxReplicas"] == 1)
            rule(case, f"{name}: may be moved away", by[("PodDisruptionBudget", item["metadata"]["name"])]["spec"]["maxUnavailable"] == 1)
            rule(case, f"{name}: scales", by[("HorizontalPodAutoscaler", item["metadata"]["name"])]["spec"]["minReplicas"] >= 1)
            two = by[("HorizontalPodAutoscaler", item["metadata"]["name"])]["spec"]["minReplicas"] >= 2
            spread = {t["topologyKey"]: t["whenUnsatisfiable"] for t in spec["topologySpreadConstraints"]}
            old = case == "real-ring"   # recorded before 27 December 2026, so it has strictSpread in its values and keeps the old rules until its next release
            rule(case, f"{name}: spread", spread == ({"kubernetes.io/hostname": "DoNotSchedule", "topology.kubernetes.io/zone": "ScheduleAnyway", **({"karpenter.sh/capacity-type": "ScheduleAnyway"} if old else {})}
                 if two else {"kubernetes.io/hostname": "ScheduleAnyway", "topology.kubernetes.io/zone": "ScheduleAnyway"}))
            rule(case, f"{name}: rules about the price of a server only in old releases", ("affinity" in spec) == (old and not two))
            metric = by[("HorizontalPodAutoscaler", item["metadata"]["name"])]["spec"]["metrics"][0]["resource"]["target"]
            rule(case, f"{name}: scales at 200m or more", metric["type"] == "AverageValue" and int(metric["averageValue"][:-1]) >= 200)
        labels = template["metadata"]["labels"]
        rule(case, f"{name}: has the name of its release", re.fullmatch(r"([0-9a-f]{8}|none)-[0-9a-f]{8}", labels["silicon/release"]) is not None)   # none: a plain install without a commit
        rule(case, f"{name}: marked as practice or not", (labels.get("silicon/practice") == "true") == practice)
        rule(case, f"{name}: leaves a dead server after 30 seconds", [t["tolerationSeconds"] for t in spec["tolerations"] if t["effect"] == "NoExecute"] == [30, 30])
        needs_all = case in ("calls", "real-ring") and spec.get("nodeSelector")
        rule(case, f"{name}: reserves little, no limit on the processor", (box["resources"]["requests"]["cpu"] == "25m" or needs_all) and "cpu" not in box["resources"]["limits"])
        settings = [e["configMapRef"]["name"] for e in box["envFrom"]]
        rule(case, f"{name}: its settings exist", all(("ConfigMap", s) in by for s in settings))
        rule(case, f"{name}: gets all addresses first, then its own settings", len(settings) == 2 and "-addresses-" in settings[0] and "-settings-" in settings[1]
             and by[("ConfigMap", settings[0])]["data"] == (MOVED if case == "sample-moved" else NO_TING if practice else ADDRESSES))
        if any(o["kind"] == "ExternalSecret" for o in objects):
            for env_name, secret, key in secrets_of(template):
                found = by.get(("ExternalSecret", secret))
                rule(case, f"{name}: {env_name} comes from an ExternalSecret", found and key in [d["secretKey"] for d in found["spec"]["data"]])
    server = by[("Deployment", app)]["spec"]["template"]["spec"]["containers"][0]
    ingress = {o["spec"]["ingressClassName"]: (o["spec"]["rules"], {k: v for k, v in o["metadata"]["annotations"].items()}) for o in objects if o["kind"] == "Ingress"}
    rule(case, "load balancers", set(ingress) == ({"alb-internal"} if practice else {"alb", "alb-internal"} if case == "everything" else {"alb"}))
    rule(case, "every load balancer gets the same", all(i == ingress[min(ingress)] for i in ingress.values()))
    notes = ingress[min(ingress)][1]
    rule(case, "ingress", notes["alb.ingress.kubernetes.io/healthcheck-path"] == "/readyz" and notes["alb.ingress.kubernetes.io/target-type"] == "ip")
    rule(case, "the certificate file is complete", by[("ConfigMap", f"{app}-rds-certificates")]["data"]["rds.pem"].count("BEGIN CERTIFICATE") > 100)
    rule(case, "server waits 10 seconds before it stops", app in STOP_FIRST or server["lifecycle"]["preStop"]["sleep"]["seconds"] == 10)
    data = next(o for o in objects if o["kind"] == "ConfigMap" and "-settings-" in o["metadata"]["name"])["data"]
    rule(case, "the region, and no rights from the server", (data["AWS_REGION"], data["AWS_EC2_METADATA_DISABLED"]) == ("ap-south-1", "true"))
    migrate = by.get(("Job", f"{app}-migrate"))
    if migrate:
        rule(case, "migrate stops after 900 seconds", migrate["spec"]["activeDeadlineSeconds"] <= 900)
    if case != "plain-helm":
        first = {wave(o) for o in objects if o["kind"] in ("ServiceAccount", "ConfigMap", "ExternalSecret", "NetworkPolicy")}
        rule(case, "wave -3", first == {"-3"})
        rule(case, "wave 0", {wave(o) for o in objects if o["kind"] == "Deployment" and not o["metadata"]["name"].endswith("-valkey")} == {"0"})
        rule(case, "wave 1", {wave(o) for o in objects if o["kind"] in ("Ingress", "HorizontalPodAutoscaler", "PodDisruptionBudget", "CronJob")} == {"1"})
        rule(case, "no Helm hooks for Argo CD", "helm.sh/hook" not in str(objects))
        if migrate:
            notes = migrate["metadata"]["annotations"]
            rule(case, "migrate is a Sync hook in wave -2", (notes["argocd.argoproj.io/hook"], notes["argocd.argoproj.io/hook-delete-policy"], wave(migrate)) == ("Sync", "BeforeHookCreation", "-2"))

every = {(o["kind"], o["metadata"]["name"]): o for o in cases["everything"]}
templates = {f"{o['kind']} {o['metadata']['name']}": t for o, t in pods(cases["everything"])}
users = sorted(name for name, t in templates.items() if any(key == "MIGRATOR_DATABASE_URL" for _, _, key in secrets_of(t)))
rule("everything", "only the migrate job gets its secret", users == ["Job every-thing-migrate"])
rule("everything", "migrate gets exactly migrate_secrets", {n for n, _, _ in secrets_of(templates["Job every-thing-migrate"])} == {"DATABASE_URL", "MIGRATOR_DATABASE_URL"})
rule("everything", "the server gets exactly its secrets", {n for n, _, _ in secrets_of(templates["Deployment every-thing"])} == {"DATABASE_URL", "SHARED_KEY"})
rule("everything", "a worker with other values", {(n, k) for n, _, k in secrets_of(templates["Deployment every-thing-other-values"])} == {("DATABASE_URL", "WORKER_DATABASE_URL")})
rule("everything", "the renderer gets no secret", not secrets_of(templates["Deployment every-thing-renderer"]))
rule("everything", "the renderer's own image", "every-thing-renderer@sha256:2" in str(templates["Deployment every-thing-renderer"]))
rule("everything", "a worker's own settings", {"name": "OWN", "value": "x $$(NOT_REPLACED)"} in templates["Deployment every-thing-plain"]["spec"]["containers"][0]["env"]
     and "OWN" not in str(templates["Deployment every-thing"]))
rule("everything", "own pods prefer the same zone", every[("Service", "every-thing-renderer")]["spec"]["trafficDistribution"] == "PreferSameZone")
rule("everything", "its Services", {n for k, n in every if k == "Service"} == {"every-thing", "every-thing-renderer", "every-thing-peers", "every-thing-public"})
rule("everything", "QUIC on port 443", {(x["port"], x["targetPort"], x["protocol"]) for x in every[("Service", "every-thing-public")]["spec"]["ports"]} == {(8090, 8090, "TCP"), (443, 8781, "UDP")})
rule("everything", "a running stream isn't cut while its copy stops", every[("Service", "every-thing-public")]["metadata"]["annotations"]["service.beta.kubernetes.io/aws-load-balancer-target-group-attributes"] == "deregistration_delay.timeout_seconds=630")
rule("everything", "the certificate is a folder only our group can read", {"name": "certificate", "secret": {"secretName": "every-thing-certificate", "defaultMode": 0o440}} in templates["Deployment every-thing"]["spec"]["volumes"]
     and "certificate" not in [v["name"] for v in templates["Deployment every-thing-renderer"]["spec"]["volumes"]])
rule("everything", "the renderer has no way out but names", every[("NetworkPolicy", "every-thing-no-way-out")]["spec"]["egress"] == [{"ports": [{"port": 53, "protocol": "UDP"}, {"port": 53, "protocol": "TCP"}]}]
     and every[("NetworkPolicy", "every-thing-no-way-out")]["spec"]["podSelector"]["matchExpressions"][0]["values"] == ["renderer"]
     and every[("NetworkPolicy", "every-thing-out")]["spec"]["podSelector"]["matchExpressions"][0]["values"] == ["renderer"])
keys = {d["remoteRef"]["key"] for (k, _), o in every.items() if k == "ExternalSecret" for d in o["spec"]["data"]}
rule("everything", "one parameter per secret", keys == {f"/silicon/production/every-thing/{n}" for n in ("DATABASE_URL", "SHARED_KEY", "WORKER_DATABASE_URL", "MIGRATOR_DATABASE_URL")})
rule("everything", "scales at 60% of a whole processor", every[("HorizontalPodAutoscaler", "every-thing")]["spec"]["metrics"][0]["resource"]["target"]["averageValue"] == "600m")
settings = next(o for (k, n), o in every.items() if k == "ConfigMap" and "-settings-" in n)["data"]
rule("everything", "settings arrive unchanged", settings == {"TEXT": 'with "quotes", a : colon and $(NOT_REPLACED)', "NUMBER": "007", "YES": "yes",
     "AWS_REGION": "ap-south-1", "AWS_EC2_METADATA_DISABLED": "true", "TRUSTED_PROXY_NETWORKS": "10.0.0.0/20,10.0.16.0/20", "PEERS_HOST": "every-thing-peers.everything.svc.cluster.local",
     "UPLOADS_BUCKET": "example-production-every-thing-uploads", "PHOTOS_BUCKET": "a-bucket-from-before"})
rule("everything", "630 seconds to stop", templates["Deployment every-thing"]["spec"]["terminationGracePeriodSeconds"] == 645)
rule("smallest", "no leftovers", {o["kind"] for o in cases["smallest"]} == {"ServiceAccount", "ConfigMap", "NetworkPolicy", "Service", "Deployment", "HorizontalPodAutoscaler", "PodDisruptionBudget", "Ingress"})

# A changed setting must start new copies: the name of the settings changes, and with it the pod.
name = {case: next(o["metadata"]["name"] for o in cases[case] if o["kind"] == "ConfigMap" and "-settings-" in o["metadata"]["name"]) for case in ("sample", "sample-changed")}
rule("sample-changed", "a changed setting changes the pods", len(set(name.values())) == 2)

# A changed address must start new copies of everything, too.
releases = [{o["metadata"]["name"]: t["spec"]["containers"][0]["envFrom"][0] for o, t in pods(cases[case])} for case in ("sample", "sample-moved")]
rule("sample-moved", "a changed address changes all pods", set(releases[0]) == set(releases[1]) and all(releases[0][n] != releases[1][n] for n in releases[0]))

# Going back to an older version: no migrate job, and everything else stays the same.
def without_migrate(case):
    return [str(o) for o in cases[case] if o["metadata"]["name"] != "sample-migrate" and not o["metadata"]["name"].startswith("sample-migrate-secrets")]


rule("sample", "has a migrate job", any(o["metadata"]["name"] == "sample-migrate" for o in cases["sample"]))
rule("sample-back", "no migrate job, the rest identical", [str(o) for o in cases["sample-back"]] == [t.replace("sample.svc", "sample-back.svc") for t in without_migrate("sample")])

# Paused: migrate runs, everything else is there with 0 copies.
kinds = [o["kind"] for o in cases["paused"]]
rule("paused", "migrate and move-data, but no autoscaler and no timed jobs", kinds.count("Job") == 2 and kinds.count("Deployment") == 2 and not {"HorizontalPodAutoscaler", "PodDisruptionBudget", "CronJob"} & set(kinds))
job = next(o for o in cases["paused"] if o["metadata"]["name"] == "waiting-move-data")
spec, first = job["spec"]["template"]["spec"], next(o for o in cases["paused"] if o["metadata"]["name"] == "waiting-migrate")
parts = spec["initContainers"][1:] + spec["containers"]
rule("paused", "move-data: after migrate, all commands in their order, once", (wave(first), wave(job), job["spec"]["backoffLimit"]) == ("-2", "-1", 0)
     and [p["command"][-1] for p in parts] == ["/old/a.db", "/old"])
rule("paused", "move-data: every part has the old files, its settings and secrets", all({"name": "old", "mountPath": "/old"} in p["volumeMounts"]
     and {"OLD_FILE", "OLD_URL", "DATABASE_URL"} <= {e["name"] for e in p["env"]} and p["resources"]["limits"]["memory"] == "1Gi" for p in parts))
rule("paused", "move-data: the part that waits for the files knows no secret", "env" not in spec["initContainers"][0] and "envFrom" not in spec["initContainers"][0])
rule("paused", "the load balancer part stays", "Ingress" in kinds and "Service" in kinds)

# Older names lead to the same server, but not in a practice copy.
rules = every[("Ingress", "every-thing")]["spec"]["rules"]
rule("everything", "older names have the same rules", [r["host"] for r in rules] == ["backend.every.example.com", "api.every.example.com", "old.every.example.com"] and all(r["http"] == rules[0]["http"] for r in rules))
rule("practice", "no older names", [r["host"] for o in cases["practice"] if o["kind"] == "Ingress" for r in o["spec"]["rules"]] == ["backend.every.example.com"])

# A practice copy: nothing real in reach.
practice = cases["practice"]
rule("practice", "no workers, jobs, public addresses", {(o["kind"], o["metadata"]["name"]) for o in practice if o["kind"] in ("Deployment", "Job", "CronJob", "Service", "Ingress", "HorizontalPodAutoscaler")}
     == {("Deployment", "every-thing"), ("Job", "every-thing-migrate"), ("Service", "every-thing"), ("Ingress", "every-thing-internal"), ("HorizontalPodAutoscaler", "every-thing")})
rule("practice", "its own AWS rights", {t["spec"]["serviceAccountName"] for _, t in pods(practice)} == {"every-thing-practice"})
rule("practice", "its own secrets", {d["remoteRef"]["key"] for o in practice if o["kind"] == "ExternalSecret" for d in o["spec"]["data"]} == {"/silicon/practice/every-thing/DATABASE_URL"})
rule("practice", "its own bucket, never the real one", next(o for o in practice if o["kind"] == "ConfigMap" and "-settings-" in o["metadata"]["name"])["data"]["PHOTOS_BUCKET"] == "example-practice-every-thing-old-photos")
ways = [o["spec"]["egress"] for o in practice if o["kind"] == "NetworkPolicy" and "Egress" in o["spec"]["policyTypes"]]
blocks = {(t["ipBlock"]["cidr"], x["port"]) for rules in ways for r in rules for t in r.get("to", []) if "ipBlock" in t for x in r["ports"]}
rule("practice", "only the databases, the load balancers, S3 and its own rights are in reach", blocks == {("10.0.64.0/20", 5432), ("10.0.64.0/20", 6379), ("10.0.0.0/20", 443), ("203.0.113.0/24", 443), ("169.254.170.23/32", 80)})
callers = [t for o in practice if o["kind"] == "NetworkPolicy" for r in o["spec"].get("ingress", []) for t in r["from"]]
rule("practice", "a stand-in for an address wins over the list", next(o for o in practice if o["kind"] == "ConfigMap" and "-settings-" in o["metadata"]["name"])["data"]["SILICON_STREAM_BACKEND_URL"] == "https://stream.invalid")
rule("practice", "asked only through the load balancer", [t["ipBlock"]["cidr"] for t in callers if "ipBlock" in t] == ["10.0.0.0/20"] and "namespaceSelector" not in str(practice))

# Apps' package checker: one address, one port, only for the app that asks for it.
def to_checker(case):
    return [r["ports"] for o in cases[case] if o["kind"] == "NetworkPolicy" for r in o["spec"].get("egress", []) if "192.0.2.77/32" in str(r.get("to"))]


rule("everything", "one port of the package checker is in reach", to_checker("everything") == [[{"port": 4312, "protocol": "TCP"}]])
rule("practice", "the package checker is not in reach", to_checker("practice") == [])

# Live calls (Ring): two programs on their own servers. One of them has the ports open on the server.
calls = {o["metadata"]["name"]: t["spec"] for o, t in pods(cases["calls"])}
livekit, media = calls["calls-livekit"], calls["calls-media"]
parts = {(o["kind"], o["metadata"]["name"]): o for o in cases["calls"]}
for name, spec, cpu in (("livekit", livekit, "1"), ("media", media, "500m")):
    rule("calls", f"{name}: own servers", spec["nodeSelector"] == {"silicon/group": "calls"} and "affinity" not in spec)
    rule("calls", f"{name}: may run there, reserves all it needs", any(t.get("value") == "calls" for t in spec["tolerations"]) and spec["containers"][0]["resources"]["requests"]["cpu"] == cpu)
    rule("calls", f"{name}: five hours to finish", spec["terminationGracePeriodSeconds"] >= 18005)
rule("calls", "ports on the server", {(x["hostPort"], x["protocol"]) for x in livekit["containers"][0]["ports"] if "hostPort" in x} == {(7881, "TCP"), (3478, "UDP"), (7882, "UDP"), (7883, "UDP")})
rule("calls", "our own pods reach them too", {"podSelector": {"matchLabels": {"app.kubernetes.io/name": "calls"}}} in parts[("NetworkPolicy", "calls-livekit-public")]["spec"]["ingress"][0]["from"])
rule("calls", "only this program has them", "hostPort" not in str(media) + str(calls["calls"]) and "nodeSelector" not in calls["calls"])
rule("calls", "livekit is healthy when its port is open", livekit["containers"][0]["livenessProbe"]["tcpSocket"] == {"port": 7880} and "httpGet" not in str(livekit))
rule("calls", "the server ends before the new one starts, without waiting", calls["calls"]["terminationGracePeriodSeconds"] == 35)
rule("calls", "inner ports", [x["port"] for x in parts[("Service", "calls")]["spec"]["ports"]] == [8080, 8081] and [x["port"] for x in parts[("Service", "calls-livekit")]["spec"]["ports"]] == [7880]
     and ("Service", "calls-media") not in parts)
rule("calls", "/rtc goes to livekit, the rest to the server", [(x["path"], x["backend"]["service"]["name"]) for x in parts[("Ingress", "calls")]["spec"]["rules"][0]["http"]["paths"]] == [("/rtc", "calls-livekit"), ("/", "calls")])
rule("calls", "the load balancer asks livekit at /", parts[("Service", "calls-livekit")]["metadata"]["annotations"]["alb.ingress.kubernetes.io/healthcheck-path"] == "/")
own = {"podSelector": {"matchLabels": {"app.kubernetes.io/name": "calls"}}}
rule("calls", "8081: only our own pods", parts[("NetworkPolicy", "calls-server-inner")]["spec"]["ingress"] == [{"from": [own], "ports": [{"port": 8081, "protocol": "TCP"}]}])
rule("calls", "7880: our own pods and the load balancer", parts[("NetworkPolicy", "calls-livekit-inner")]["spec"]["ingress"] == [
     {"from": [own], "ports": [{"port": 7880, "protocol": "TCP"}]}, {"from": [{"ipBlock": {"cidr": "10.0.0.0/20"}}], "ports": [{"port": 7880, "protocol": "TCP"}]}])


# Ring's own Valkey: it stays through releases, only Ring's pods reach it, and it reaches nothing.
ring = {(o["kind"], o["metadata"]["name"]): o for o in cases["real-ring"]}
valkey = ring[("Deployment", "ring-valkey")]
rule("real-ring", "Valkey: one copy, never two", valkey["spec"]["replicas"] == 1 and valkey["spec"]["strategy"] == {"type": "Recreate"}
     and valkey["spec"]["template"]["spec"]["nodeSelector"] == {"karpenter.sh/capacity-type": "on-demand"})
rule("real-ring", "Valkey: runs before the programs that need it", wave(valkey) == "-1")
rule("real-ring", "Valkey: a release doesn't restart it", "silicon/release" not in str(valkey) and "silicon/commit" not in str(valkey) and "configMapRef" not in str(valkey))
rule("real-ring", "Valkey: only Ring's own pods reach it", ring[("NetworkPolicy", "ring-valkey")]["spec"]["ingress"] == [
     {"from": [{"podSelector": {"matchLabels": {"app.kubernetes.io/name": "ring"}}}], "ports": [{"port": 6379, "protocol": "TCP"}]}])
rule("real-ring", "Valkey: it reaches nothing", ring[("NetworkPolicy", "ring-no-way-out")]["spec"]["podSelector"]["matchExpressions"][0]["values"] == ["valkey"]
     and "valkey" in str(ring[("NetworkPolicy", "ring-out")]["spec"]["podSelector"]))
rule("real-ring", "LiveKit finds it", next(o for (kind, n), o in ring.items() if kind == "ConfigMap" and "-settings-" in n)["data"]["LIVEKIT_REDIS_ADDRESS"] == "ring-valkey:6379")

print("\n".join(failed) if failed else f"ok   {passed} rules in {len(cases)} cases")
sys.exit(1 if failed else 0)
