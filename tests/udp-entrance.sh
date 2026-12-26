#!/usr/bin/env bash
# For the rehearsal, in the real cluster: does AWS make a load balancer for UDP, the way the chart asks for it (Stream), and do packets come through?
#   tests/udp-entrance.sh [KUBECTL_CONTEXT]
# It makes a namespace of its own with one tiny program that sends every packet back, and deletes it at the end, also after a failure.
# The load balancer exists for some minutes and costs a few cents. Nothing of our apps is touched. It needs kubectl, helm and python3.
set -euo pipefail; cd "$(dirname "$0")/.."; k() { kubectl ${context:+--context "$context"} "$@"; }; context="${1:-}"; ns=udp-try; began=$SECONDS
! k get namespace $ns > /dev/null 2>&1 || { echo "STOPPED: the namespace $ns is there already"; exit 2; }
trap 'echo "cleaning up"; k delete namespace '$ns' --wait=true --timeout=600s > /dev/null' EXIT
class=$(sed -n 's/^  loadBalancerClass: \([^ ]*\).*/\1/p' chart/backend/values.yaml | head -1); [ -n "$class" ]
notes=$(grep -o 'service.beta.kubernetes.io/aws-load-balancer-[a-z-]*: [^ ]*' chart/backend/templates/server.yaml | sed 's/^/    /')
k apply --server-side -f - > /dev/null <<YAML
apiVersion: v1
kind: Namespace
metadata: { name: $ns, labels: { pod-security.kubernetes.io/enforce: restricted } }
---
apiVersion: v1
kind: Pod
metadata: { name: echo, namespace: $ns, labels: { app: echo } }
spec:
  automountServiceAccountToken: false
  securityContext: { runAsNonRoot: true, runAsUser: 65532, seccompProfile: { type: RuntimeDefault } }
  containers:
    - name: echo
      image: public.ecr.aws/docker/library/python:3.13-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e
      command: [python3, -c]
      args:
        - |
          import http.server, socket, threading
          class Ready(http.server.BaseHTTPRequestHandler):
              def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
              def log_message(self, *a): pass
          threading.Thread(target=http.server.HTTPServer(("", 8080), Ready).serve_forever, daemon=True).start()
          s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("", 8781))
          while True:
              data, who = s.recvfrom(2048); s.sendto(b"back " + data, who)
      ports: [{ containerPort: 8080 }, { containerPort: 8781, protocol: UDP }]
      readinessProbe: { httpGet: { path: /readyz, port: 8080 } }
      securityContext: { allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: { drop: [ALL] } }
      resources: { requests: { cpu: 25m, memory: 32Mi }, limits: { memory: 64Mi } }
---
apiVersion: v1
kind: Service
metadata:
  name: echo
  namespace: $ns
  annotations:
$notes
spec:
  type: LoadBalancer
  loadBalancerClass: $class
  selector: { app: echo }
  ports: [{ name: udp-8781, port: 443, targetPort: 8781, protocol: UDP }]
YAML
k -n $ns wait --for=condition=Ready pod/echo --timeout=600s > /dev/null; echo "the program runs after $((SECONDS-began)) s"
for _ in $(seq 60); do host=$(k -n $ns get service echo -o jsonpath='{.status.loadBalancer.ingress[0].hostname}'); [ -n "$host" ] && break; sleep 5; done
[ -n "$host" ] || { k -n $ns describe service echo | tail -8; echo "NO LOAD BALANCER after 5 minutes"; exit 1; }
echo "AWS made the load balancer after $((SECONDS-began)) s"
python3 - "$host" <<'PY'
import socket, sys, time
began, sent = time.time(), 0
while time.time() - began < 420:      # AWS needs some minutes until its address is known and it sends packets on
    try:
        where = socket.getaddrinfo(sys.argv[1], 443, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(2); sent += 1
        s.sendto(b"hello", where)
        if s.recvfrom(100)[0] == b"back hello":
            good = 0
            for i in range(100):
                s.sendto(b"%d" % i, where)
                try: good += s.recvfrom(100)[0].startswith(b"back ")
                except TimeoutError: pass
            print(f"UDP WORKS: the first answer after {time.time() - began:.0f} s, then {good} of 100 packets came back"); sys.exit(good < 90)
    except (OSError, TimeoutError):
        time.sleep(5)
print(f"NO PACKET CAME BACK, {sent} sent"); sys.exit(1)
PY
