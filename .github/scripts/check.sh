#!/usr/bin/env bash
# All quick checks of this repo, side by side: .github/scripts/check.sh [NAME...]      (without a name: all of them)
# It needs Docker, git, openssl and Python 3 with PyYAML (another Python: PYTHON=/path/to/python).
set -uo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd -P)"; cd "$root" || exit 1
python="${PYTHON:-python3}"; out="$root/.test-output/argocd/check"; mkdir -p "$out"
actionlint=rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
shellcheck=koalaman/shellcheck:v0.12.0@sha256:58f379f5dc85dd049c9795f66706745f7cf9c8638f5149f4a5b87c0d42de4149
kubeconform=ghcr.io/yannh/kubeconform:v0.8.0-alpine@sha256:6b90a5f23d846140ce0194fe050b1995e546eba938f3a6bf10c039dd5e24588f
kubectl=alpine/k8s:1.37.4@sha256:cab28545efcaa712d0493994d01040683f625ee4db65aa43c37d8e666a65a887
inside() { docker run --rm --name "silicon-infra-argo-check-$$-$RANDOM" -v "$root:/repo:ro" -w /repo "$@"; }

workflows() { # also finds mistakes in the shell parts, with shellcheck
  local ours=(.github/workflows/{check,deploy,record-release,self-check}.yml deploys/backend.example.yml)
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
argocd() { # our own files, and Argo CD as it is after our changes to it
  "$python" tests/argocd/argo_schemas.py "$out/argo" && mkdir -p "$out/install" || return 1
  inside --entrypoint kubectl "$kubectl" kustomize argocd/install > "$out/install/all.yaml" || return 1
  inside -v "$out/argo:/schemas:ro" -v "$out/install:/install:ro" "$kubeconform" -strict -summary -skip CustomResourceDefinition \
    -kubernetes-version 1.37.4 -schema-location default -schema-location '/schemas/{{ .ResourceKind }}_{{ .ResourceAPIVersion }}.json' \
    argocd/production /install/all.yaml
}
terraform_() { sh tests/terraform/run.sh || { cat .test-output/terraform/*.txt; return 1; }; }

all=(workflows shell private chart unit argocd terraform_); [ $# -gt 0 ] && all=("$@")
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
