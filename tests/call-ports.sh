#!/usr/bin/env bash
# Does the rule in platform/templates/call-ports.yaml forbid everything that Kubernetes' level "restricted" forbids, except LiveKit's ports?
# It asks a real cluster, but only as a rehearsal (--dry-run=server): no pod is ever started. It makes two empty namespaces and a copy of the
# rule that counts only in one of them, and takes all three away again.
#
#   tests/call-ports.sh KUBECTL_CONTEXT
#
# The other namespace has the level "restricted". Each bad pod must be refused in both, so the rule is as strict as Kubernetes itself.
set -euo pipefail
context="${1:-}"; [ -n "$context" ] || { sed -n 2,8p "$0"; exit 2; }
root="$(cd "$(dirname "$0")/.." && pwd)"; id="call-ports-$$"; bad=0
k() { kubectl --context "$context" "$@"; }
clean() { k delete validatingadmissionpolicybinding,validatingadmissionpolicy "$id" --ignore-not-found > /dev/null 2>&1; k delete namespace "$id" "$id-restricted" --ignore-not-found --wait=false > /dev/null 2>&1; }
trap clean EXIT
for name in "$id" "$id-restricted"; do
  level=privileged; [ "$name" = "$id" ] || level=restricted
  echo "{apiVersion: v1, kind: Namespace, metadata: {name: $name, labels: {pod-security.kubernetes.io/enforce: $level}}}" | k create -f - > /dev/null
done
helm template platform "$root/platform" --show-only templates/call-ports.yaml --set region=eu-west-1,logGroup=/x,networkCidr=10.0.0.0/16 --set-json "callPortsNamespaces=[\"$id\"]" |
  sed "s/name: call-ports$/name: $id/; s/policyName: call-ports$/policyName: $id/" | k create -f - > /dev/null
problems="$(for _ in $(seq 10); do sleep 2; k get validatingadmissionpolicy "$id" -o jsonpath='{.status.typeChecking.expressionWarnings}'; done | sort -u)"
[ -z "$problems" ] || { echo "FAILED  Kubernetes finds mistakes in the rule: $problems"; bad=1; }

# pod LABEL PATCH: a pod that "restricted" allows, changed by PATCH (JSON merge patch; ports and security settings belong to its only container)
pod() { python3 - "$1" "$2" <<'P'
import json, sys
label, patch = sys.argv[1], json.loads(sys.argv[2])
c = {"name": "a", "image": "example.com/none", "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}}
spec = {"securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}}, "containers": [c]}
def merge(a, b):
    for key, value in b.items():
        if value is None: a.pop(key, None)
        elif isinstance(value, dict) and isinstance(a.get(key), dict): merge(a[key], value)
        else: a[key] = value
merge(c, patch.get("container", {})); merge(spec, patch.get("spec", {}))
if "init" in patch:
    i = json.loads(json.dumps(c)); i["name"] = "i"; merge(i, patch["init"]); spec["initContainers"] = [i]
print(json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "t", "labels": {"app.kubernetes.io/component": label}, "annotations": patch.get("annotations", {})}, "spec": spec}))
P
}
ask() { pod "$2" "$3" | k -n "$1" create --dry-run=server -f - 2>&1 > /dev/null || true; }
yes() { local said; said="$(ask "$id" "$2" "$3")"; if [ -z "$said" ]; then echo "ok      allowed: $1"; else echo "FAILED  should be allowed: $1: ${said:0:300}"; bad=1; fi; }
no() {
  local rule level; rule="$(ask "$id" "$2" "$3")"; level="$(ask "$id-restricted" "$2" "$3")"
  if [[ "$rule" != *"$id"*denied* ]]; then echo "FAILED  our rule lets it through: $1 ${rule:0:300}"; bad=1
  elif [[ "$level" != *PodSecurity* ]]; then echo "FAILED  restricted would allow it, so this test is wrong: $1 ${level:0:200}"; bad=1
  else echo "ok      refused by both: $1"; fi
}
live='{"container":{"ports":[{"containerPort":7880},{"containerPort":7881,"hostPort":7881,"protocol":"TCP"},{"containerPort":3478,"hostPort":3478,"protocol":"UDP"},{"containerPort":7882,"hostPort":7882,"protocol":"UDP"},{"containerPort":7892,"hostPort":7892,"protocol":"UDP"}]}}'
port() { echo "{\"container\":{\"ports\":[{\"containerPort\":$1,\"hostPort\":$1,\"protocol\":\"$2\"}]}}"; }
yes "a normal pod" server '{}'
yes "LiveKit with its planned ports" livekit "$live"
yes "a pod with an extra right that restricted allows" server '{"container":{"securityContext":{"capabilities":{"add":["NET_BIND_SERVICE"]}}}}'
yes "volumes that restricted allows" server '{"spec":{"volumes":[{"name":"t","emptyDir":{}},{"name":"c","configMap":{"name":"c"}},{"name":"s","secret":{"secretName":"s"}}]}}'
no "the same ports for another program" server "$live"
no "LiveKit on port 443" livekit "$(port 443 TCP)"
no "LiveKit on 7882 with TCP" livekit "$(port 7882 TCP)"
no "LiveKit on 7881 with UDP" livekit "$(port 7881 UDP)"
no "LiveKit on 7893" livekit "$(port 7893 UDP)"
no "a port on the server in a first container" livekit "{\"init\":$(port 443 TCP | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["container"]))')}"
no "the server's network" livekit '{"spec":{"hostNetwork":true}}'
no "the server's processes" livekit '{"spec":{"hostPID":true}}'
no "the server's memory" livekit '{"spec":{"hostIPC":true}}'
no "a folder of the server" livekit '{"spec":{"volumes":[{"name":"h","hostPath":{"path":"/"}}]}}'
no "a privileged container" livekit '{"container":{"securityContext":{"privileged":true,"allowPrivilegeEscalation":true}}}'
no "more rights later" livekit '{"container":{"securityContext":{"allowPrivilegeEscalation":true}}}'
no "nothing said about more rights" livekit '{"container":{"securityContext":{"allowPrivilegeEscalation":null}}}'
no "no security settings at all" livekit '{"container":{"securityContext":null}}'
no "capabilities not dropped" livekit '{"container":{"securityContext":{"capabilities":null}}}'
no "one capability added" livekit '{"container":{"securityContext":{"capabilities":{"add":["NET_ADMIN"]}}}}'
no "root allowed by the pod" livekit '{"spec":{"securityContext":{"runAsNonRoot":null}}}'
no "root allowed by the container" livekit '{"container":{"securityContext":{"runAsNonRoot":false}}}'
no "user 0 in the container" livekit '{"container":{"securityContext":{"runAsUser":0}}}'
no "user 0 in the pod" livekit '{"spec":{"securityContext":{"runAsUser":0}}}'
no "no seccomp profile" livekit '{"spec":{"securityContext":{"seccompProfile":null}}}'
no "seccomp switched off in the container" livekit '{"container":{"securityContext":{"seccompProfile":{"type":"Unconfined"}}}}'
no "AppArmor switched off" livekit '{"container":{"securityContext":{"appArmorProfile":{"type":"Unconfined"}}}}'
no "AppArmor switched off by an annotation" livekit '{"annotations":{"container.apparmor.security.beta.kubernetes.io/a":"unconfined"}}'
no "all of /proc" livekit '{"container":{"securityContext":{"procMount":"Unmasked"}},"spec":{"hostUsers":false}}'
no "a kernel setting" livekit '{"spec":{"securityContext":{"sysctls":[{"name":"kernel.msgmax","value":"1"}]}}}'
no "a check that asks another host" livekit '{"container":{"livenessProbe":{"httpGet":{"host":"192.0.2.1","port":80}}}}'
no "a last step that asks another host" livekit '{"container":{"lifecycle":{"preStop":{"httpGet":{"host":"192.0.2.1","port":80}}}}}'
no "a bad first container" livekit '{"init":{"securityContext":{"privileged":true,"allowPrivilegeEscalation":true}}}'
[ "$bad" = 0 ] && echo "GOOD: the rule is as strict as restricted, except for LiveKit's ports" || { echo "NOT GOOD"; exit 1; }
