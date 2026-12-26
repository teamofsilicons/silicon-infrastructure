#!/usr/bin/env bash
# Do NetworkPolicies hold in this cluster? Without the setting in platform/templates/servers.yaml EKS ignores them and says nothing.
# Two small pods try to reach the cluster's own address. The one with a rule against it must fail.
#   argocd/install/network-check.sh KUBECTL_CONTEXT
set -euo pipefail
k() { kubectl --context "$1" -n network-check "${@:2}"; }
context="$1"
trap 'kubectl --context "$context" delete namespace network-check --wait=false > /dev/null 2>&1' EXIT
kubectl --context "$context" delete namespace network-check --ignore-not-found --timeout=60s > /dev/null
kubectl --context "$context" create namespace network-check > /dev/null
k "$context" apply -f - > /dev/null <<'Y'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: closed }
spec: { podSelector: { matchLabels: { way: closed } }, policyTypes: [Egress], egress: [] }
Y
for way in open closed; do
  # A new pod may be open for a moment, until the rules reach it. So it waits first.
  k "$context" apply -f - > /dev/null <<Y
apiVersion: v1
kind: Pod
metadata: { name: $way, labels: { way: $way } }
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  containers:
    - name: try
      image: public.ecr.aws/docker/library/python:3.13-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e
      command: [python, -c, "import os, socket, time; time.sleep(15); socket.create_connection((os.environ['KUBERNETES_SERVICE_HOST'], 443), 5)"]
Y
done
result() {
  for _ in $(seq 100); do
    phase="$(k "$context" get pod "$1" -o 'jsonpath={.status.phase}')"
    case "$phase" in Succeeded|Failed) echo "$phase"; return;; esac; sleep 3
  done
  echo "no answer"
}
open="$(result open)"; closed="$(result closed)"
if [ "$open" = Succeeded ] && [ "$closed" = Failed ]; then echo "yes: the open pod got through, the closed one didn't"; exit 0; fi
if [ "$open" = "no answer" ] || [ "$closed" = "no answer" ]; then   # says nothing about the rules: a pod didn't even start
  echo "NO ANSWER. A test pod did not run within 5 minutes. Nothing is known about the network rules, so stop here. What the cluster says:" >&2
  { k "$context" get pod -o wide; k "$context" get events --sort-by=.lastTimestamp | tail -12; kubectl --context "$context" get nodes; } >&2 || true
  exit 1
fi
echo "NO. The pod without a rule: $open (must be Succeeded). The pod with a rule against everything: $closed (must be Failed)." >&2
echo "Stop here: practice copies could reach the real world. Look at the ConfigMap amazon-vpc-cni in kube-system." >&2
exit 1
