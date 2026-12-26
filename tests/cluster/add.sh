#!/usr/bin/env bash
# Puts a backend into the trial cluster, or updates it. IMAGE is a finished image in this computer's Docker.
#   tests/cluster/add.sh [options] APP IMAGE POD_YAML
#   --settings FILE       a settings.yaml with the values of `env:`. Missing addresses of our own backends are filled in
#   --secrets FILE        NAME=value lines, {key} is replaced by 32 random bytes. Missing secrets are made up, and addresses of
#                         databases point to the trial Postgres
#   --worker NAME=IMAGE   the image of a worker with its own `dockerfile`
#   --set KEY=VALUE       changes one value of the chart
#   --practice            as a practice copy
#   --timeout SECONDS     how long it may take, 180 without it
source "$(dirname "$0")/lib.sh"
settings=""; secrets=""; workers=(); more=(); practice=""; limit=180
while :; do case "${1:-}" in
  --settings) settings="$2"; shift 2;; --secrets) secrets="$2"; shift 2;; --worker) workers+=("$2"); shift 2;; --set) more+=(--set "$2"); shift 2;;
  --practice) practice=yes; shift;; --timeout) limit="$2"; shift 2;; *) break;; esac; done
[ $# = 3 ] || { sed -n 2,10p "$0"; exit 2; }
app="$1" image="$2" pod="$3"
t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT; in="$t/add-$app"; mkdir -p "$in"
port="$(docker port "$C-registry" 5000/tcp | head -1 | sed 's/.*://')"
upload() { # image, name in the image store. Prints the digest
  docker tag "$1" "127.0.0.1:$port/$2:trial"
  docker push "127.0.0.1:$port/$2:trial" | sed -n 's/.*digest: \(sha256:[0-9a-f]*\).*/\1/p' | tail -1; docker rmi "127.0.0.1:$port/$2:trial" >/dev/null 2>&1 || true
}
digest="$(upload "$image" "silicon/$app")"; [ -n "$digest" ] || { echo "the image $image could not be loaded"; exit 1; }
printf 'image: { repository: silicon/%s, digest: "%s" }\ncommit: "%s"\nimages:\n' "$app" "$digest" "$(printf '%s' "$digest" | shasum | cut -c1-40)" > "$in/release.yaml"
for worker in ${workers[@]+"${workers[@]}"}; do
  printf '  %s: { repository: silicon/%s-%s, digest: "%s" }\n' "${worker%%=*}" "$app" "${worker%%=*}" "$(upload "${worker#*=}" "silicon/$app-${worker%%=*}")" >> "$in/release.yaml"
done
cp "$pod" "$in/pod.yaml"; if [ -n "$settings" ]; then cp "$settings" "$in/settings.yaml"; fi; if [ -n "$secrets" ]; then cp "$secrets" "$in/given-secrets"; fi
[ -z "$practice" ] || touch "$in/practice"
(cd "$repo" && tar -cf - chart scripts tests/cluster/values.py -C "$t" "add-$app") | tools sh -c "rm -rf 'add-$app' chart; tar xf -"
# Makes the values, the database's commands and the made-up secrets.
tools python tests/cluster/values.py "$app" "$C-registry:5000"
tools cat "add-$app/database.sql" | kube -n trial exec -i deploy/postgres -- psql -q -v ON_ERROR_STOP=1 -U postgres >/dev/null
tools cat store.json | kube apply -f - >/dev/null
kube create namespace "$app" --dry-run=client -o json | kube apply -f - >/dev/null
tools helm upgrade --install "$app" "add-$app/chart" -n "$app" -f "add-$app/values.yaml" -f "add-$app/platform.yaml" ${more[@]+"${more[@]}"} --wait --timeout "${limit}s" >/dev/null
echo "$app runs: https://backend.$app.teamofsilicons.com inside the cluster"
