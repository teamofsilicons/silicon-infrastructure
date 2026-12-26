#!/usr/bin/env bash
# Makes an empty cluster ready for the backends: servers, Argo CD, and what must not be in Git. Argo CD then does the rest and keeps it
# that way. Run it once, and again after a change in this folder or in Terraform's settings. Running it twice does no harm.
#
#   argocd/install/setup.sh KUBECTL_CONTEXT
#
# It needs kubectl, helm, terraform, aws and python3, a sign-in to AWS, and terraform/production/2-cluster must be finished.
# The key of the cluster App comes from AWS Parameter Store and goes straight into the cluster. Nothing secret is printed or saved.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$here/../.."; context="${1:-}"
[ -n "$context" ] || { sed -n 2,8p "$0"; exit 2; }
k() { kubectl --context "$context" "$@"; }
say() { echo; echo "== $*"; }
notes=()

# SETTINGS: only the test in tests/argocd gives a file here.
settings="$(if [ -n "${SETTINGS:-}" ]; then cat "$SETTINGS"; else terraform -chdir="$root/terraform/production/2-cluster" output -json argocd_settings; fi)"
setting() { python3 -c 'import json, sys; print(json.loads(sys.argv[1])[sys.argv[2]])' "$settings" "$1"; }

say "1. Servers. Without them Argo CD itself would wait for ever"
helm template platform "$root/platform" --show-only templates/servers.yaml --set-json "switches=$(setting platform)" \
  --set-string "region=$(setting region),logGroup=$(setting log-group),networkCidr=$(setting network-cidr),certificateZoneId=$(setting certificate-zone-id)" |
  k apply --server-side --force-conflicts -f -

say "2. Argo CD"
k apply --server-side --force-conflicts -k "$here" > /dev/null
# The key of the cluster App, or "None" if nobody has stored one yet. Any other answer from AWS stops the script here.
app="$(aws ssm get-parameters --region "$(setting region)" --with-decryption --names /silicon/github/cluster-app --query 'Parameters[0].Value' --output text)"
[ "$app" != None ] || app=""
printf %s "$app" | python3 "$here/secrets.py" "$settings" | k apply --server-side --force-conflicts -f - > /dev/null
if [ -n "$app" ]; then
  k -n argocd scale --replicas=1 deployment argocd-notifications-controller > /dev/null
  k -n argocd rollout restart deployment argocd-notifications-controller > /dev/null # reads its key only at the start
else
  k -n argocd scale --replicas=0 deployment argocd-notifications-controller > /dev/null
  notes+=("The green and red marks on GitHub are missing, because /silicon/github/cluster-app isn't in Parameter Store yet. Keep SILICON_DEPLOYS off
  until it is. Without that key Argo CD can read this repo only if it is public.")
fi
for part in statefulset/argocd-application-controller deployment/argocd-repo-server deployment/argocd-applicationset-controller; do
  k -n argocd rollout status --timeout=600s "$part" # AWS needs a minute or two for the first server
done

say "3. Do the network rules hold?"
"$here/network-check.sh" "$context"

say "4. Everything else, from Git"
k apply -f "$root/argocd/production/root.yaml"
echo "Now Argo CD installs the shared parts and all backends that have a release. Watch it with:"
echo "  kubectl --context $context -n argocd get applications"
if [ "$(setting certificates)" = "[]" ]; then
  notes+=("No certificate is ready yet, so the load balancer is missing. Add the DNS records (terraform output dns_records in terraform/production/1-base),
  run terraform apply in 1-base and 2-cluster, and this script again.")
fi
for note in ${notes[@]+"${notes[@]}"}; do echo; echo "STILL MISSING: $note"; done
