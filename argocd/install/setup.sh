#!/usr/bin/env bash
# Installs or updates Argo CD in a cluster and gives it what must not be in Git. A person runs it once, and after changes in this folder.
#
#   export REGISTRY=... BUCKET_PREFIX=... LOAD_BALANCER_CIDRS='["10.0.0.0/20"]' DATA_CIDRS='["10.0.64.0/20"]' S3_CIDRS='[...]'
#   export BUCKET_NAMES='{"hook": {"uploads": "the-name-of-a-bucket-that-exists-already"}}'      # only if there are such buckets
#   argocd/install/setup.sh KUBECTL_CONTEXT
#
# The values are outputs of Terraform. The key of the cluster App comes from AWS Parameter Store, /silicon/github/cluster-app
# (JSON: app_id, installation_id, private_key), and goes straight into the cluster. Nothing secret is printed or saved here.
set -euo pipefail
export REGISTRY BUCKET_PREFIX LOAD_BALANCER_CIDRS
here="$(cd "$(dirname "$0")" && pwd)"; context="${1:-}"
[ -n "$context" ] && [ -n "${REGISTRY:-}" ] && [ -n "${BUCKET_PREFIX:-}" ] && [ -n "${LOAD_BALANCER_CIDRS:-}" ] || { sed -n 2,10p "$0"; exit 2; }
k() { kubectl --context "$context" "$@"; }
k apply --server-side --force-conflicts -k "$here"
aws ssm get-parameter --with-decryption --name /silicon/github/cluster-app --query Parameter.Value --output text |
  python3 "$here/secrets.py" |
  k apply --server-side --force-conflicts -f - > /dev/null
k -n argocd rollout restart deployment argocd-notifications-controller > /dev/null # reads its key only at the start
k -n argocd rollout status --timeout=300s statefulset/argocd-application-controller
k -n argocd rollout status --timeout=300s deployment/argocd-repo-server
k apply -f "$here/../production/root.yaml"
