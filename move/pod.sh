#!/usr/bin/env bash
# A pod in the cluster, only for the days of the move. It reaches the new databases, so the copies don't go through anybody's computer.
#
#   move/pod.sh start DATABASE_HOST      makes it, with the scripts of this folder in /move
#   move/pod.sh fetch NAME < TWO_LINES   it fetches a tar over a short-lived link into /work/NAME (the two lines: send-files.sh)
#   move/pod.sh save NAME < FILE         puts something small and private into /work/NAME, for example the list or an address
#   move/pod.sh run COMMAND...           runs something in it, for example: /move/all.sh put /work/list /work/copies
#   move/pod.sh door [PORT]              the new database on this computer, port 15432, as long as this runs. For new-databases.sh:
#                                        ADMIN_URL='postgres://USER@DATABASE_HOST:15432/postgres?hostaddr=127.0.0.1&sslmode=verify-full&sslrootcert=FILE'
#   move/pod.sh away                     deletes it with everything in it
#
# CONTEXT=...: the kubectl context. ROOM=5Gi: its disk. It has no AWS rights and nobody can call it. It reaches the databases and, for links, the
# internet. Addresses and links come only over the input, so they stand in no command and in no log.
set -euo pipefail; here="$(cd "$(dirname "$0")" && pwd)"; what="${1:-}"; [ $# = 0 ] || shift
k() { kubectl ${CONTEXT:+--context "$CONTEXT"} "$@"; }
name() { [[ "${1:-}" =~ ^[a-z0-9_-]+([./][a-z0-9_-]+)*$ ]] || { echo "STOPPED: \"${1:-}\" is not a simple name like copies/hook" >&2; exit 2; }; echo "$1"; }

start() {
  local host="${1:?the address of the new database server is missing}" room="${ROOM:-5Gi}"
  [[ "$host" =~ ^[a-z0-9.-]+$ && "$room" =~ ^[0-9]+Gi$ ]] || { echo "STOPPED: wrong address or room"; exit 2; }
  ! k get namespace move > /dev/null 2>&1 || { echo "STOPPED: it is there already. move/pod.sh away deletes it"; exit 2; }
  k apply --server-side -f - > /dev/null <<YAML
apiVersion: v1
kind: Namespace
metadata: { name: move, labels: { pod-security.kubernetes.io/enforce: restricted } }
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: move, namespace: move }
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  ingress: []
  egress:
    - ports: [{ port: 53, protocol: UDP }, { port: 53, protocol: TCP }]
    - to: [{ ipBlock: { cidr: 10.0.0.0/8 } }, { ipBlock: { cidr: 172.16.0.0/12 } }, { ipBlock: { cidr: 192.168.0.0/16 } }]
      ports: [{ port: 5432, protocol: TCP }]
    - to: [{ ipBlock: { cidr: 0.0.0.0/0, except: [10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16] } }]
      ports: [{ port: 443, protocol: TCP }]
YAML
  local files=(); for f in all.sh copy-postgres.sh compare-postgres.sh facts.sh databases.txt relay.py; do files+=(--from-file="$here/$f"); done
  k -n move create configmap scripts "${files[@]}" > /dev/null
  k -n move create configmap rds --from-file=rds.pem="$here/../chart/backend/files/rds-certificates.txt" > /dev/null
  # Both containers are user 999, called postgres in the first one, so both can read what the other writes.
  k apply --server-side -f - > /dev/null <<YAML
apiVersion: v1
kind: Pod
metadata: { name: copy, namespace: move, annotations: { karpenter.sh/do-not-disrupt: "true" } }
spec:
  restartPolicy: Never
  terminationGracePeriodSeconds: 1
  automountServiceAccountToken: false
  enableServiceLinks: false
  nodeSelector: { karpenter.sh/capacity-type: on-demand }   # a cheap server can disappear in the middle
  securityContext: { runAsNonRoot: true, runAsUser: 999, runAsGroup: 999, fsGroup: 999, seccompProfile: { type: RuntimeDefault } }
  containers:
    - name: postgres
      image: public.ecr.aws/docker/library/postgres:18@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579
      command: [sleep, infinity]
      securityContext: &closed { allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: { drop: [ALL] } }
      resources: { requests: { cpu: 500m, memory: 512Mi, ephemeral-storage: $room }, limits: { memory: 2Gi } }
      volumeMounts: &places
        - { name: work, mountPath: /work }
        - { name: tmp, mountPath: /tmp }
        - { name: scripts, mountPath: /move, readOnly: true }
        - { name: rds, mountPath: /certificates, readOnly: true }
    - name: fetch
      image: public.ecr.aws/docker/library/python:3.13-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e
      command: [python3, /move/relay.py]
      env: [{ name: DATABASE_HOST, value: "$host" }]
      securityContext: *closed
      resources: { requests: { cpu: 25m, memory: 64Mi }, limits: { memory: 256Mi } }
      volumeMounts: *places
  volumes:
    - { name: work, emptyDir: { sizeLimit: $room } }
    - { name: tmp, emptyDir: { sizeLimit: 256Mi } }
    - { name: scripts, configMap: { name: scripts, defaultMode: 0555 } }
    - { name: rds, configMap: { name: rds } }
YAML
  k -n move wait --for=condition=Ready pod/copy --timeout=600s > /dev/null
  echo "The pod is ready."
}

case "$what" in
  start) start "$@";;
  fetch) n="$(name "${1:-}")"; k -n move exec -i copy -c fetch -- sh -c 'umask 077; mkdir -p "/work/$1" && exec python3 -c "$2" "/work/$1"' _ "$n" "$(cat "$here/fetch.py")";;
  save) n="$(name "${1:-}")"; k -n move exec -i copy -c postgres -- sh -c 'umask 077; mkdir -p "$(dirname "/work/$1")" && cat > "/work/$1"' _ "$n";;
  run) k -n move exec -i copy -c postgres -- "$@";;
  door) exec kubectl ${CONTEXT:+--context "$CONTEXT"} -n move port-forward --address 127.0.0.1 pod/copy "${1:-15432}:5432";;
  away) k delete namespace move;;
  *) sed -n 2,14p "$0"; exit 2;;
esac
