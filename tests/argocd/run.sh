#!/usr/bin/env bash
# Releases in a real small cluster: k3s, Argo CD as argocd/install sets it up, the chart, the sample app, and the real scripts
# release.py and record_release.py. Only GitHub and AWS are stand-ins (trial.py). About 18 minutes. It needs Docker only. Last results: RESULTS.md.
# ONLY="good moves" runs only these parts, to look for a mistake.
#   tests/github.sh releases tests/argocd/run.sh          or          tests/remote.sh -- tests/argocd/run.sh
# Output: .test-output/argocd/. It takes away everything it made.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd -P)"; cd "$root"
id="silicon-infra-argo-$$"; out="$root/.test-output/argocd/$id"; mkdir -p "$out/images"
k3s=rancher/k3s:v1.37.4-k3s1@sha256:df13d70f3ae9f8b4fc60516ef6c78d6f7da7367e41016611ed9a7f2e9b804f9a
tools=alpine/k8s:1.37.4@sha256:cab28545efcaa712d0493994d01040683f625ee4db65aa43c37d8e666a65a887
end() {
  code=$?
  [ "$code" = 0 ] || docker logs --tail 15 "$id-k3s" 2>&1 | cut -c1-200 || true
  docker rm -f -v "$id-k3s" "$id-registry" "$id-open" "$id-check" > /dev/null 2>&1 || true; docker network rm "$id" > /dev/null 2>&1 || true
  docker image ls -q --filter "label=trial=$id" | sort -u | xargs docker rmi -f > /dev/null 2>&1 || true
}
trap end EXIT; trap 'exit 130' INT TERM HUP
say() { echo "[$((SECONDS / 60)):$(printf %02d $((SECONDS % 60)))] $*"; }
k() { docker exec -i "$id-k3s" kubectl "$@"; }

docker network create "$id" > /dev/null
docker run -d --name "$id-registry" --network "$id" --network-alias registry -p 127.0.0.1::5000 registry:3 > /dev/null
port="$(docker port "$id-registry" 5000 | head -1 | sed 's/.*://')"
printf 'mirrors:\n  "registry.test:5000":\n    endpoint: ["http://registry:5000"]\n' > "$out/registries.yaml"
docker run -d --privileged --name "$id-k3s" --network "$id" --tmpfs /run --tmpfs /var/run -v "$root:/repo:ro" -v "$out/images:/images:ro" \
  -v "$out/registries.yaml:/etc/rancher/k3s/registries.yaml:ro" "$k3s" server --disable traefik,servicelb --kubelet-arg=max-pods=200 \
  --node-label=karpenter.sh/capacity-type=on-demand > /dev/null

# A second cluster that ignores network rules, as EKS does without our setting. network-check.sh must notice it.
docker run -d --privileged --name "$id-open" --hostname open --network "$id" --tmpfs /run --tmpfs /var/run "$k3s" server --disable traefik,servicelb,metrics-server,local-storage \
  --disable-network-policy --tls-san "$id-open" > /dev/null
( for _ in $(seq 90); do docker exec "$id-open" kubectl -n default get serviceaccount default > /dev/null 2>&1 && break; sleep 1; done
  docker exec "$id-open" cat /etc/rancher/k3s/k3s.yaml | sed "s/127.0.0.1/$id-open/" > "$out/open.yaml"
  if docker run --rm --name "$id-check" --network "$id" -v "$root:/repo:ro" -v "$out/open.yaml:/config:ro" -e KUBECONFIG=/config "$tools" \
    bash /repo/argocd/install/network-check.sh default > "$out/open.txt" 2>&1; then echo "it said yes" >> "$out/open.txt"; exit 1; fi
  grep -q 'against everything: Succeeded' "$out/open.txt" ) & open=$!

# The sample app, once as it is and once for each way to be broken. A broken version is another image, as in real life.
docker build -q -t "$id-server" --label "trial=$id" sample-app > "$out/server.txt" & server=$!
docker build -q -t "$id-renderer" --label "trial=$id" -f sample-app/renderer/Dockerfile sample-app > "$out/renderer.txt" & renderer=$!
wait $server && wait $renderer || { echo "the sample app can't be built"; exit 1; }
put() { # image, repository: pushes it, and notes `repository digest version`
  docker tag "$1" "localhost:$port/$2" && docker push -q "localhost:$port/$2" > /dev/null
  echo "$2 $(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$1" | grep "localhost:$port/$2@" | sed 's/.*@//' | tail -1) $3" >> "$out/images/list"
}
for version in one two ready crash errors migrate; do
  printf 'FROM %s\nLABEL trial=%s\nENV SAMPLE_VERSION=%s SAMPLE_BREAK=%s\n' "$id-server" "$id" "$version" "$version" | docker build -q -t "$id-$version" - > /dev/null
done
for app in good never crash errors migrate alone moves; do
  case $app in good|moves) other=two;; never|alone) other=ready;; *) other=$app;; esac
  put "$id-one" "silicon/$app" one; put "$id-$other" "silicon/$app" "$other"; put "$id-renderer" "silicon/$app-renderer" renderer
done
say "images are ready"
for _ in $(seq 90); do k get --raw /readyz > /dev/null 2>&1 && k -n kube-system get deploy metrics-server > /dev/null 2>&1 && break; sleep 1; done
k apply -f /repo/tests/argocd/trial.yaml > /dev/null
k -n trial wait --for=condition=Ready pod --all --timeout=180s > /dev/null
say "cluster is ready"
wait $open && say "ok      network-check.sh notices a cluster that ignores network rules" || { cat "$out/open.txt"; say "FAILED  network-check.sh"; exit 1; }
docker rm -f -v "$id-open" > /dev/null
k -n trial exec github -- apk add -q --no-cache openssl git git-daemon py3-yaml
k -n trial exec -i github -- env ONLY="${ONLY:-}" python3 /repo/tests/argocd/trial.py 2>&1 | tee "$out/trial.txt"
