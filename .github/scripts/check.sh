#!/usr/bin/env bash
# All quick checks of this repo, side by side: .github/scripts/check.sh [NAME...]      (without a name: all of them)
# It needs Docker, git, openssl and Python 3 with PyYAML (another Python: PYTHON=/path/to/python).
set -uo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd -P)"; cd "$root" || exit 1
. tests/again.sh
python="${PYTHON:-python3}"; out="$root/.test-output/argocd/check"; mkdir -p "$out"
actionlint=rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
shellcheck=koalaman/shellcheck:v0.12.0@sha256:58f379f5dc85dd049c9795f66706745f7cf9c8638f5149f4a5b87c0d42de4149
kubeconform=ghcr.io/yannh/kubeconform:v0.8.0-alpine@sha256:6b90a5f23d846140ce0194fe050b1995e546eba938f3a6bf10c039dd5e24588f
helm=alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba
kubectl=alpine/k8s:1.37.4@sha256:cab28545efcaa712d0493994d01040683f625ee4db65aa43c37d8e666a65a887
inside() { docker run --rm --name "silicon-infra-argo-check-$$-$RANDOM" -v "$root:/repo:ro" -w /repo "$@"; }

workflows() { # also finds mistakes in the shell parts, with shellcheck
  local ours=(.github/workflows/{check,deploy,packages,publish-packages,record-release,release-website,releases,self-check,website}.yml deploys/backend.example.yml)
  # actionlint 1.7.12 is older than job.workflow_repository and job.workflow_sha
  inside "$actionlint" -no-color -ignore 'property "workflow_(repository|sha)" is not defined' .github/workflows/*.yml deploys/backend.example.yml || return 1
  # Every action of somebody else at a full commit. No pull_request_target. No values placed directly into a script.
  ! grep -nE '^\s*(- )?uses:' .github/workflows/*.yml | grep -vE '@[0-9a-f]{40} # v[0-9]' || return 1
  ! grep -nE '^\s*pull_request_target' .github/workflows/*.yml deploys/*.yml || return 1
  "$python" .github/scripts/workflow_rules.py "${ours[@]}"
}
private() { tests/no-secrets.sh && if [ -e .git ]; then tests/no-secrets.sh HEAD; fi; }
shell() {
  inside "$shellcheck" --severity=warning deploys/*.sh .github/scripts/*.sh argocd/install/*.sh tests/argocd/*.sh || return 1
  # shellcheck disable=SC2046  # our own file names have no spaces
  inside "$shellcheck" --shell=bash --severity=error $(find . -name '*.sh' -not -path './.test-output/*' -not -path '*/.terraform/*' | sort)
}
chart() { tests/chart/static.sh; } # lint, render, kubeconform, the script's tests, and whether all values.yaml are up to date
unit() { "$python" -m unittest discover -s deploys/tests; }
conform() { # folder with the schemas of other people's kinds, then the paths to check
  local schemas="$1"; shift; mkdir -p "$out/cache-$schemas"
  again inside --user "$(id -u):$(id -g)" -v "$out:/out" "$kubeconform" -strict -summary -skip CustomResourceDefinition,APIService -kubernetes-version 1.37.4 -cache "/out/cache-$schemas" \
    -schema-location "/out/$schemas/{{ .ResourceKind }}_{{ .ResourceAPIVersion }}.json" -schema-location default "$@"
}
argocd() { # our own files, and Argo CD as it is after our changes to it
  "$python" tests/argocd/argo_schemas.py "$out/argocd-schemas" && mkdir -p "$out/argocd-install" || return 1
  local wait # Argo CD's own file comes from GitHub, whose file server sometimes doesn't answer. Any other mistake is reported at once
  for wait in 15 45 90 0; do
    inside --entrypoint kubectl "$kubectl" kustomize argocd/install > "$out/argocd-install/all.yaml" 2> "$out/argocd-install/problem.txt" && break
    if [ "$wait" = 0 ] || ! grep -q 'raw.githubusercontent.com' "$out/argocd-install/problem.txt"; then cat "$out/argocd-install/problem.txt" >&2; return 1; fi
    sleep "$wait"
  done
  conform argocd-schemas argocd/production /out/argocd-install/all.yaml
}
platform() { # the shared parts of the cluster, with Terraform's settings and switches passed through all files
  rm -rf "$out/platform"; mkdir -p "$out/platform"
  "$python" tests/argocd/argo_schemas.py "$out/platform-schemas" || return 1
  "$python" tests/argocd/check_platform.py "$out/platform" "$helm" || return 1
  conform platform-schemas /out/platform/{platform-normal,platform-other,helper-external-secrets,helper-metrics-server,helper-cert-manager}.yaml
}
terraform_() { sh tests/terraform/run.sh || { cat .test-output/terraform/*.txt; return 1; }; }

all=(workflows shell private chart unit argocd platform terraform_); [ $# -gt 0 ] && all=("$@")
start=$SECONDS; pids=(); failed=(); passed=0
for name in "${all[@]}"; do
  ( began=$SECONDS; "$name" > "$out/$name.log" 2>&1; code=$?; echo "$((SECONDS - began))" > "$out/$name.time"; exit $code ) & pids+=($!)
done
for i in "${!all[@]}"; do
  name="${all[$i]}"
  # Without Docker's lines about loading images.
  if wait "${pids[$i]}"; then passed=$((passed + 1)); echo "ok      ${name%_} ($(cat "$out/$name.time") s)"
  else failed+=("$name"); echo "FAILED  ${name%_}"; grep -vE '^[0-9a-f]{12}: |^(Digest|Status): |Pulling from|^Unable to find image' "$out/$name.log" | tail -60 | sed 's/^/        /'
    .github/scripts/note.sh "${name%_}" "$out/$name.log"; fi
done
echo "$((SECONDS - start)) s, $passed of ${#all[@]} passed"
[ "$passed" = ${#all[@]} ]
