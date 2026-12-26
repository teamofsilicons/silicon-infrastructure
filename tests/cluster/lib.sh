# Shared by up.sh, add.sh and down.sh. CLUSTER is the first part of every name in Docker, so two clusters can live side by side.
set -euo pipefail
C="${CLUSTER:-silicon-infra-chart}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
K3S=rancher/k3s:v1.37.4-k3s1
kube() { docker exec -i "$C-server" kubectl "$@"; }
tools() { docker run --rm -i --network "$C-net" -v "$C-work:/work" -e KUBECONFIG=/work/kubeconfig -w /work "$C-tools" "$@"; }
until_true() { # seconds, what we wait for, command
  local end=$(($(date +%s) + $1)) what="$2"; shift 2
  until "$@" >/dev/null 2>&1; do [ "$(date +%s)" -lt "$end" ] || { echo "gave up waiting for $what" >&2; return 1; }; sleep 1; done
}
