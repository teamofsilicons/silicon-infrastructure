#!/usr/bin/env python3
"""Do Terraform's settings and switches arrive where they should? Without a cluster, only with Docker: check_platform.py FOLDER HELM_IMAGE
Made-up Terraform outputs go through the real files: secrets.py, the templates in argocd/production/, then platform/ and the
finished programs. Helm fills in Argo CD's templates here, because both know the same functions. The results stay in FOLDER
for kubeconform."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT, OUT, IMAGE = Path(__file__).resolve().parents[2], Path(sys.argv[1]).resolve(), sys.argv[2]
SETTINGS = {
    "registry": "registry.example.com", "region": "eu-west-1", "bucket-prefix": "example", "bucket-names": '{"hook":{"files":"old-bucket"}}',
    "load-balancer-cidrs": '["10.30.0.0/26"]', "data-cidrs": '["10.30.10.0/24"]', "s3-cidrs": '["192.0.2.0/24"]', "network-cidr": "10.30.0.0/16", "package-checker": "192.0.2.77/32",
    "certificates": '["arn:aws:acm:eu-west-1:000000000000:certificate/example"]', "certificate-zone": "", "certificate-zone-id": "", "log-group": "/silicon/production/apps"}
SWITCHES = {
    "normal": {"cpuLimits": {"normal": 4, "calls": 4}, "publicAddresses": True, "internalLoadBalancer": False, "certificates": False},
    "other": {"spot": True, "cpuLimits": {"normal": 9, "spot": 8, "calls": 3}, "publicAddresses": False, "internalLoadBalancer": True, "backSoon": True, "certificates": True}}
bad = 0


def check(right, text):
    global bad
    bad += not right
    print(("ok      " if right else "FAILED  ") + text)


def helm(*arguments):
    done = subprocess.run(["docker", "run", "--rm", "--name", f"silicon-infra-argo-helm-{os.getpid()}", "-v", f"{ROOT}:/repo:ro", "-v", f"{OUT}:/out", "-w", "/repo",
                           "--entrypoint", "helm", IMAGE, *map(str, arguments)], capture_output=True, text=True, timeout=180, check=False)
    if done.returncode:
        sys.exit(f"helm {' '.join(map(str, arguments))}\n{done.stderr[-2000:]}")
    return done.stdout


def fill(text, params):
    """What Argo CD makes of a template."""
    folder = OUT / "fill"
    (folder / "templates").mkdir(parents=True, exist_ok=True)
    (folder / "Chart.yaml").write_text("{apiVersion: v2, name: fill, version: 1.0.0}")
    (folder / "templates/all.yaml").write_text("filled: {{ tpl .Values.text .Values.params | toJson }}")  # a list alone is no object for Helm
    (folder / "values.yaml").write_text(yaml.safe_dump({"text": text, "params": params}))
    return yaml.safe_load(yaml.safe_load(helm("template", "fill", "/out/fill"))["filled"])


def objects(text):
    return {(o["kind"], o["metadata"]["name"]): o for o in yaml.safe_load_all(text) if o}


sets = {o["metadata"]["name"]: o["spec"] for file in ("platform", "backends") for o in yaml.safe_load_all((ROOT / f"argocd/production/{file}.yaml").read_text())}
key = json.dumps({"app_id": 1, "installation_id": 2, "private_key": "k"})
found = {}
for name, switches in SWITCHES.items():
    settings = {**SETTINGS, "platform": json.dumps(switches), **({"certificate-zone": "certs.example.com", "certificate-zone-id": "ZEXAMPLE"} if switches["certificates"] else {})}
    made = subprocess.run([sys.executable, ROOT / "argocd/install/secrets.py", json.dumps(settings)], input=key, capture_output=True, text=True, check=True).stdout
    cluster = {"metadata": next(s["metadata"] for s in json.loads(made)["items"] if s["metadata"]["name"] == "in-cluster")}
    values = fill(sets["platform"]["template"]["spec"]["source"]["helm"]["values"], cluster)
    (OUT / "values.yaml").write_text(yaml.safe_dump(values))
    text = helm("template", "platform", "platform", "-n", "platform", "-f", "/out/values.yaml")
    (OUT / f"platform-{name}.yaml").write_text(text)
    release = {**cluster, "path": {"segments": ["apps", "hook", "production"]}}
    found[name] = (objects(text), fill(sets["helpers"]["generators"][0]["matrix"]["generators"][1]["list"]["elementsYaml"], cluster),
                   fill(sets["backends"]["template"]["spec"]["source"]["helm"]["values"], release)["platform"])

(now, helpers, app), (other, more, other_app) = found["normal"], found["other"]
pools = lambda all_: {n: o["spec"]["limits"]["cpu"] for (kind, n), o in all_.items() if kind == "NodePool"}
public = lambda all_: {o["spec"]["advancedNetworking"]["associatePublicIPAddress"] for (kind, _), o in all_.items() if kind == "NodeClass"}
classes = lambda all_: sorted(n for kind, n in all_ if kind == "IngressClassParams")
check(pools(now) == {"normal": "4", "calls": "4"} and pools(other) == {"normal": "9", "calls": "3"}, "cpuLimits reach the two groups of servers, and the old switch `spot` does nothing")
# The CTO's rule for every project: no server that AWS may take back. Karpenter calls the others "on-demand". Each group must say so itself.
prices = [[r.get("values") for r in o["spec"]["template"]["spec"]["requirements"] if r["key"] == "karpenter.sh/capacity-type" and r["operator"] == "In"]
          for all_ in (now, other) for (kind, _), o in all_.items() if kind == "NodePool"]
check(len(prices) == 4 and all(p == [["on-demand"]] for p in prices), "every group of servers takes only normal ones")
words = re.compile(r"aws_spot|instance_market_options|capacity_type|capacity_provider|spot_price|SPOT")
found_in = [str(f.relative_to(ROOT)) for f in (ROOT / "terraform").rglob("*.tf") if ".terraform" not in f.parts and words.search(f.read_text())]
check(not found_in, f"nothing in Terraform asks for a server that AWS may take back {found_in or ''}")
check(public(now) == {True} and public(other) == {False}, "switch publicAddresses reaches both kinds of servers")
check(classes(now) == ["alb"] and classes(other) == ["alb", "alb-internal"], "switch internalLoadBalancer makes the second load balancer")
check(app["loadBalancers"] == ["public"] and other_app["loadBalancers"] == ["public", "internal"], "and the backends use it")
check([h["helper"] for h in helpers] == ["external-secrets", "metrics-server"] and [h["helper"] for h in more][2:] == ["cert-manager"], "switch certificates adds cert-manager")
# In a matrix the first list wins, and a cluster brings these fields itself. The same name in ours would give every helper the cluster's name.
check(not {"name", "nameNormalized", "server", "project", "metadata"} & {field for h in more for field in h}, "no field of the helpers has the name of a cluster's field")
# Kubernetes' level "restricted" forbids ports on a server. On 26 December 2026 LiveKit therefore didn't start in Mumbai, and no test had seen it before.
open_level = yaml.safe_load((ROOT / "platform/values.yaml").read_text())["callPortsNamespaces"]
needs_ports = sorted({f.parts[-3] for f in (ROOT / "apps").glob("*/production/pod.yaml") if re.search(r"^ +calls_server: true", f.read_text(), re.M)})
labels = yaml.safe_dump(sets["backends"]["template"]["spec"]["syncPolicy"]["managedNamespaceMetadata"]["labels"], width=1000)
level = {n: {k.split("/")[1]: v for k, v in fill(labels, {"path": {"segments": ["apps", n, "production"]}}).items()} for n in [*open_level, "accounts", "hook"]}
check(needs_ports == open_level and all(v == {"enforce": "privileged" if n in open_level else "restricted", "warn": "restricted", "audit": "restricted"} for n, v in level.items()),
      f"only {open_level} may open ports on a server, everybody else has the strict level")
guard, bound = now["ValidatingAdmissionPolicy", "call-ports"]["spec"], now["ValidatingAdmissionPolicyBinding", "call-ports"]["spec"]
check(guard["failurePolicy"] == "Fail" and bound["validationActions"] == ["Deny"]
      and bound["matchResources"]["namespaceSelector"]["matchExpressions"] == [{"key": "kubernetes.io/metadata.name", "operator": "In", "values": open_level}],
      "and there our own rule refuses the rest, also when it can't decide")
page = other["Ingress", "back-soon"]
answer = json.loads(page["metadata"]["annotations"]["alb.ingress.kubernetes.io/actions.back-soon"])
check(("Ingress", "back-soon") not in now and answer == {"type": "fixed-response", "fixedResponseConfig": {
    "contentType": "text/html", "statusCode": "503", "messageBody": (ROOT / "platform/files/back-soon.html").read_text().strip()}}, "switch backSoon answers 503 with our page")
back = page["spec"]["rules"]
check(len(back) == 1 and "host" not in back[0] and back[0]["http"]["paths"][0]["backend"]["service"] == {"name": "back-soon", "port": {"name": "use-annotation"}}
      and page["metadata"]["annotations"]["alb.ingress.kubernetes.io/group.order"] == "1000", "for every address, and as the very last rule")
shared = yaml.safe_load((ROOT / "chart/backend/values.yaml").read_text())["ingress"]["annotations"]
check(shared.items() <= page["metadata"]["annotations"].items() and "group.order" not in (ROOT / "chart/backend/templates/server.yaml").read_text(),
      "the backends come before it, with the same ports")
check(("ClusterIssuer", "letsencrypt") not in now and other["ClusterIssuer", "letsencrypt"]["spec"]["acme"]["solvers"][0]["dns01"]["route53"]["hostedZoneID"] == "ZEXAMPLE",
      "and the issuer with its zone")
door = now["IngressClassParams", "alb"]["spec"]
check(door["certificateARNs"] == json.loads(SETTINGS["certificates"]) and door["loadBalancerName"] == "silicon-production"
      and {"key": "idle_timeout.timeout_seconds", "value": "900"} in door["loadBalancerAttributes"], "load balancer: certificates, name, 900 seconds")
check(now["ClusterSecretStore", "aws"]["spec"]["provider"]["aws"] == {"service": "ParameterStore", "region": "eu-west-1"}, "secrets come from Parameter Store in our region")
check("log_group_name: /silicon/production/apps" in now["ConfigMap", "logs"]["data"]["fluent-bit.yaml"], "logs go to Terraform's group")
check(now["ConfigMap", "amazon-vpc-cni"]["metadata"]["namespace"] == "kube-system", "network rules are switched on in kube-system")
check(app["region"] == "eu-west-1" and app["dataCidrs"] == ["10.30.10.0/24"] and app["s3Cidrs"] == ["192.0.2.0/24"] and app["bucketNames"] == {"files": "old-bucket"}, "a backend gets the region, the networks and only its own buckets")
projects = {o["metadata"]["name"]: o["spec"] for file in ("root", "project") for o in yaml.safe_load_all((ROOT / f"argocd/production/{file}.yaml").read_text()) if o["kind"] == "AppProject"}
used = {(o["template"]["spec"]["project"], s["repoURL"]) for o in sets.values() for s in [o["template"]["spec"]["source"]] if "{{" not in s["repoURL"]} | {("default", h["repo"]) for h in more}
check(all(repo in projects[name]["sourceRepos"] for name, repo in used), "every project that is used is in our own files, and allows its sources")
may = {(k["group"], k["kind"]) for k in projects["backends"]["namespaceResourceWhitelist"]}
check({("", "Pod"), ("apps", "ReplicaSet"), ("batch", "Job")} <= may, "Argo CD may see the pods of a backend, or no release would ever turn green")
check(("", "Secret") not in may, "and it may not touch a Secret")
waves = {(o["kind"], o["metadata"]["name"]): int(o["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave", 0))
         for file in (ROOT / "argocd/production").glob("*.yaml") for o in yaml.safe_load_all(file.read_text())}
check(waves.pop(("Application", "root")) > max(waves.values()), "root comes after everything it installs, so it never waits for itself")
without, files = (objects(helm("template", "platform", "platform", "-n", "platform", "-f", "/out/values.yaml", "--set", f"oldFileNames={on}")) for on in ("false", "true"))
old = files["Ingress", "old-file-names"]
notes, rules = old["metadata"]["annotations"], old["spec"]["rules"]
sent = json.loads(notes["alb.ingress.kubernetes.io/actions.briefcase"])["redirectConfig"]
check(set(files) - set(without) == {("Ingress", "old-file-names")} and [(r["host"], [p["path"] for p in r["http"]["paths"]]) for r in rules] == [("api.briefcase.teamofsilicons.com", ["/api/v1/public/"])]
      and (sent["host"], sent["path"], sent["query"], sent["statusCode"]) == ("backend.briefcase.teamofsilicons.com", "/#{path}", "#{query}", "HTTP_302"),
      "oldFileNames sends only shared files of the old name to today's address, and adds nothing else")
check(shared.items() <= notes.items() and 0 < int(notes["alb.ingress.kubernetes.io/group.order"]) < 1000, "after the backends and before the page for everything else")
values = yaml.safe_load((OUT / "values.yaml").read_text())
(OUT / "values.yaml").write_text(yaml.safe_dump({**values, "certificates": []}))
early = objects(helm("template", "platform", "platform", "-n", "platform", "-f", "/out/values.yaml"))
check(set(files) - set(early) == {(kind, name) for kind in ("IngressClass", "IngressClassParams") for name in ("alb", "alb-internal")} | {("Ingress", "back-soon"), ("Ingress", "old-file-names")},
      "without a certificate only the load balancers are missing")

# setup.sh itself, with the real Helm. kubectl and aws only write down what they are asked.
bin_, seen = OUT / "bin", OUT / "seen"
bin_.mkdir(exist_ok=True)
for name, text in {
        "kubectl": f'echo "kubectl $*" >> {seen}; case "$*" in *"-f -") cat >> {seen};; *"pod open"*) echo Succeeded;; *"pod closed"*) echo Failed;; esac',
        "aws": 'if [ "$AWS" = refused ]; then echo "AccessDenied" >&2; exit 254; fi; echo "$AWS"',
        "helm": f'exec docker run --rm --name silicon-infra-argo-setup-{os.getpid()} -v "{ROOT}:{ROOT}:ro" --entrypoint helm {IMAGE} "$@"'}.items():
    (bin_ / name).write_text(f"#!/bin/sh\n{text}\n")
    (bin_ / name).chmod(0o755)
(OUT / "settings.json").write_text(json.dumps({**SETTINGS, "certificates": "[]", "certificate-zone-id": "ZEXAMPLE", "platform": json.dumps(SWITCHES["other"])}))
for answer, title in ((key, "with the key of the cluster App"), ("None", "without that key"), ("refused", "when AWS refuses")):
    seen.write_text("")
    done = subprocess.run(["bash", ROOT / "argocd/install/setup.sh", "trial"], capture_output=True, text=True, timeout=180, check=False,
                          env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "SETTINGS": str(OUT / "settings.json"), "AWS": answer})
    did, said = seen.read_text(), done.stdout + done.stderr
    if answer == "refused":
        right = done.returncode != 0 and "root.yaml" not in did
    else:
        with_key = answer == key
        right = done.returncode == 0 and did.index("kind: NodePool") < did.index(" -k ") < did.index("root.yaml") and "No certificate is ready yet" in said \
            and ("silicon-infrastructure" in did.split("in-cluster", 1)[1].split("kubectl", 1)[0]) == with_key and ("marks on GitHub are missing" in said) != with_key \
            and f"--replicas={int(with_key)} deployment argocd-notifications-controller" in did
    check(right, f"setup.sh {title}" + ("" if right else f" (exit {done.returncode}): " + " ".join(said.split())[-700:]))
# The log program itself, with one made-up file. Only the last step is different: it prints instead of sending to CloudWatch.
logs = now["DaemonSet", "logs"]["spec"]["template"]["spec"]["containers"][0]
config = yaml.safe_load(now["ConfigMap", "logs"]["data"]["fluent-bit.yaml"])
config["pipeline"]["inputs"][0] |= {"exit_on_eof": True, "read_from_head": True}
config["pipeline"]["outputs"] = [{"name": "stdout", "match": "*"}]
folder = OUT / "logs"
(folder / "log/containers").mkdir(parents=True, exist_ok=True)
(folder / "state").mkdir(exist_ok=True)
(folder / "fluent-bit.yaml").write_text(json.dumps(config))   # JSON is YAML too
lines = ["INFO started", "INFO GET /healthz 200", "ERROR GET /readyz 503 no database"]
for app_name in ("hook", "argocd"):
    (folder / f"log/containers/server-x1_{app_name}_server-{'a' * 64}.log").write_text("".join(f"2026-01-01T00:00:00.000000000Z stdout F {line} {app_name}\n" for line in lines))
done = subprocess.run(["docker", "run", "--rm", "--name", f"silicon-infra-argo-logs-{os.getpid()}", "--user", "0", "--read-only", "--cap-drop", "ALL", "-v", f"{folder}:/config:ro",
                       "-v", f"{folder}/log:/var/log:ro", "--tmpfs", "/state", logs["image"], *logs["args"]], capture_output=True, text=True, timeout=120, check=False)
said = done.stdout + done.stderr
right = "hook.server.server-x1" in said and "started hook" in said and "no database hook" in said and "/healthz" not in said and "argocd" not in said
check(right, "the log program reads the backends' lines, without health checks and without other programs")
if not right:
    print(said[-1500:])
# The finished programs, as they will be. Terraform ties AWS roles to these exact ServiceAccounts.
accounts = {n for kind, n in now if kind == "ServiceAccount"}
for h in more:
    (OUT / "values.yaml").write_text(h["values"])
    text = helm("template", h["helper"], h["helper"], "--repo", h["repo"], "--version", h["version"], "-n", "platform", "-f", "/out/values.yaml", "--include-crds")
    (OUT / f"helper-{h['helper']}.yaml").write_text(text)
    part = objects(text)
    accounts |= {n for kind, n in part if kind == "ServiceAccount"}
    if h["helper"] == "external-secrets":
        check(part["Deployment", "external-secrets"]["spec"]["template"]["spec"]["nodeSelector"] == {"karpenter.sh/capacity-type": "on-demand"}, "External Secrets runs on a normal server")
    for (kind, n), o in part.items():
        if kind == "Deployment":
            check(all(c.get("resources", {}).get("requests", {}).get("memory") for c in o["spec"]["template"]["spec"]["containers"]), f"{n} reserves memory")
check({"external-secrets", "logs", "cert-manager"} <= accounts, "ServiceAccounts have the names that Terraform expects")
sys.exit(1 if bad else 0)
