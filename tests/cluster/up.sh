#!/usr/bin/env bash
# Starts a trial cluster in Docker: three servers, Postgres 18, a load balancer, and stand-ins for AWS. Needs only Docker and openssl.
#   [CLUSTER=name] [PARTS="valkey s3 certificates"] tests/cluster/up.sh
source "$(dirname "$0")/lib.sh"
parts=" ${PARTS-valkey s3} "
[ -z "$(docker ps -aq --filter "name=^$C-server$")" ] || { echo "the cluster $C is there already. Take it away with down.sh first"; exit 1; }
t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT
start=$(date +%s); say() { echo "[$(($(date +%s) - start)) s] $*"; }

# A certificate authority of its own. It signs the load balancer's and the database's certificates.
apps="practice friend accounts apps briefcase browser calc commit connect contacts dm extend hook interfaces organizations payments present remind ring sample spacestation starter stream ting waveform write"
names="DNS:postgres.trial.svc.cluster.local,DNS:postgres.trial,DNS:*.teamofsilicons.com"
for app in $apps; do names="$names,DNS:*.$app.teamofsilicons.com"; done
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout "$t/ca.key" -out "$t/ca.pem" -subj "/CN=Trial cluster" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -keyout "$t/tls.key" -out "$t/tls.csr" -subj "/CN=trial" 2>/dev/null
printf 'subjectAltName=%s\nbasicConstraints=CA:FALSE\n' "$names" > "$t/names"
openssl x509 -req -in "$t/tls.csr" -CA "$t/ca.pem" -CAkey "$t/ca.key" -set_serial 1 -days 30 -extfile "$t/names" -out "$t/tls.crt" 2>/dev/null
openssl rand -hex 16 > "$t/postgres-password"; token="$(openssl rand -hex 16)"

docker network create "$C-net" >/dev/null; docker volume create "$C-work" >/dev/null
# One image with everything the scripts need, so that nothing has to be installed on this computer.
docker build -q -t "$C-tools" - >/dev/null <<'F' &
FROM python:3-alpine
RUN pip install -q --root-user-action=ignore --disable-pip-version-check pyyaml
COPY --from=alpine/helm:latest /usr/bin/helm /usr/local/bin/helm
F
building=$!
docker run -d --name "$C-registry" --network "$C-net" -p 127.0.0.1::5000 registry:3 >/dev/null
mkdir -p "$t/etc/rancher/k3s"
printf 'mirrors:\n  "%s-registry:5000":\n    endpoint: ["http://%s-registry:5000"]\n' "$C" "$C" > "$t/etc/rancher/k3s/registries.yaml"
node() { # name, what k3s does
  local name="$1"; shift
  docker create --name "$C-$name" --hostname "$name" --network "$C-net" --privileged --tmpfs /run --tmpfs /var/run -v /var/lib/rancher/k3s -v /var/lib/kubelet \
    -e K3S_TOKEN="$token" ${URL:+-e K3S_URL="$URL"} "$K3S" "$@" >/dev/null
  docker cp -q "$t/etc" "$C-$name:/"; docker start "$C-$name" >/dev/null
}
# The first server has the network 10.42.0.0/24 and stands for the networks of the load balancer and the databases: no app runs there.
URL="" node server server --disable=traefik,servicelb,local-storage --tls-san="$C-server" --node-taint=node-role.kubernetes.io/control-plane=true:NoSchedule \
  --node-label=topology.kubernetes.io/zone=zone-0
until_true 90 "Kubernetes" kube get --raw /readyz
until_true 60 "the names service" kube -n kube-system get deployment coredns metrics-server
URL="https://$C-server:6443" node a agent --node-label=topology.kubernetes.io/zone=zone-a --node-label=karpenter.sh/capacity-type=on-demand &
URL="https://$C-server:6443" node b agent --node-label=topology.kubernetes.io/zone=zone-b --node-label=karpenter.sh/capacity-type=on-demand &
until_true 90 "three servers" sh -c "[ \"\$(docker exec $C-server kubectl get nodes --no-headers | grep -cw Ready)\" = 3 ]"
say "three servers are ready"
wait "$building"
docker exec "$C-server" cat /etc/rancher/k3s/k3s.yaml | sed "s#https://127.0.0.1:6443#https://$C-server:6443#" > "$t/kubeconfig"
tar -C "$t" -cf - ca.pem ca.key tls.crt tls.key postgres-password kubeconfig | tools tar xf -

kube create namespace trial >/dev/null
for f in tls.crt tls.key postgres-password; do docker cp -q "$t/$f" "$C-server:/tmp/$f"; done
kube -n trial create secret generic trial --from-file=/tmp/tls.crt --from-file=/tmp/tls.key --from-file=/tmp/postgres-password >/dev/null
kube apply -f - < "$repo/tests/cluster/helpers.yaml" >/dev/null
case "$parts" in *" valkey "*) kube apply -f - < "$repo/tests/cluster/valkey.yaml" >/dev/null;; esac
case "$parts" in *" s3 "*) kube apply -f - < "$repo/tests/cluster/s3.yaml" >/dev/null;; esac
# Secrets: the real operator, with a made-up store instead of AWS. add.sh fills it.
tools helm upgrade --install external-secrets external-secrets --repo https://charts.external-secrets.io --version 3.0.0 -n external-secrets --create-namespace \
  --set-json 'global.tolerations=[{"operator":"Exists"}]' --set-json 'global.nodeSelector={"node-role.kubernetes.io/control-plane":"true"}' --wait --timeout 180s >/dev/null
say "the secrets operator runs"
case "$parts" in *" certificates "*)
  kube apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.19.2/cert-manager.yaml >/dev/null
  docker cp -q "$t/ca.pem" "$C-server:/tmp/ca.pem"; docker cp -q "$t/ca.key" "$C-server:/tmp/ca.key"
  kube -n cert-manager create secret tls trial-ca --cert=/tmp/ca.pem --key=/tmp/ca.key >/dev/null
  kube -n cert-manager rollout status deployment --timeout=120s >/dev/null
  issuer() { printf 'apiVersion: cert-manager.io/v1\nkind: ClusterIssuer\nmetadata: { name: letsencrypt }\nspec: { ca: { secretName: trial-ca } }\n' | kube apply -f -; }
  until_true 60 "cert-manager" issuer; say "cert-manager runs";;
esac
kube -n trial wait --for=condition=Available deployment --all --timeout=180s >/dev/null
for part in coredns metrics-server; do   # they stay on the first server, so that a test may stop the others. The restart also loads our names
  kube -n kube-system patch deployment "$part" -p '{"spec":{"template":{"spec":{"nodeSelector":{"node-role.kubernetes.io/control-plane":"true"}}}}}' >/dev/null
  kube -n kube-system rollout status deployment "$part" --timeout=120s >/dev/null
done
say "the cluster $C is ready. Next: tests/cluster/add.sh APP IMAGE POD_YAML"
