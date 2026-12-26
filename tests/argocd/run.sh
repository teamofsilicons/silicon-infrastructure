#!/usr/bin/env bash
# Releases in a real small cluster: k3s, Argo CD as argocd/install sets it up, the chart, the sample app, and the real scripts
# release.py and record_release.py. Only GitHub and AWS are stand-ins (trial.py). About 12 minutes. It needs Docker only.
#   tests/github.sh releases tests/argocd/run.sh          or          tests/remote.sh -- tests/argocd/run.sh
# Output: .test-output/argocd/. It takes away everything it made.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd -P)"; cd "$root"
id="silicon-infra-argo-$$"; out="$root/.test-output/argocd/$id"; mkdir -p "$out/images"
k3s=rancher/k3s:v1.37.4-k3s1@sha256:df13d70f3ae9f8b4fc60516ef6c78d6f7da7367e41016611ed9a7f2e9b804f9a
end() {
  code=$?
  [ "$code" = 0 ] || docker logs --tail 15 "$id-k3s" 2>&1 | cut -c1-200 || true
  docker rm -f -v "$id-k3s" "$id-registry" > /dev/null 2>&1 || true; docker network rm "$id" > /dev/null 2>&1 || true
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
  -v "$out/registries.yaml:/etc/rancher/k3s/registries.yaml:ro" "$k3s" server --disable traefik,servicelb --kubelet-arg=max-pods=200 > /dev/null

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
for app in good never crash errors migrate; do
  case $app in good) other=two;; never) other=ready;; *) other=$app;; esac
  put "$id-one" "silicon/$app" one; put "$id-$other" "silicon/$app" "$other"; put "$id-renderer" "silicon/$app-renderer" renderer
done
say "images are ready"
for _ in $(seq 90); do k get --raw /readyz > /dev/null 2>&1 && k -n kube-system get deploy metrics-server > /dev/null 2>&1 && break; sleep 1; done
k apply -f /repo/tests/argocd/trial.yaml > /dev/null
k -n trial wait --for=condition=Ready pod --all --timeout=180s > /dev/null
say "cluster is ready"
k -n trial exec -i github -- python3 /repo/tests/argocd/trial.py 2>&1 | tee "$out/trial.txt"
