#!/usr/bin/env bash
# The checks that need no cluster: helm lint, helm template, kubeconform, the rules in check_rendered.py, and the script's own tests.
# Needs Docker. Run it from anywhere: tests/chart/static.sh
set -uo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd -P)"; cd "$root" || exit 1
. tests/again.sh
out="$root/.test-output/chart"; mkdir -p "$out/rendered" "$out/schemas"; rm -f "$out"/rendered/* "$out"/part-*; id="silicon-infra-chart-static-$$"
KUBERNETES="${KUBERNETES:-1.37.4}"; started=0

# Every part says "good" in its own file, and at the end we count. So a part that dies without a word is noticed too.
part() { local name="$1"; shift; "$@" > "$out/part-$name.txt" 2>&1 && echo good > "$out/part-$name.good"; }
python_parts() {
  docker run --rm --name "$id-python" -v "$root:/repo:ro" -v "$out:/out:ro" -w /repo -e PYTHONDONTWRITEBYTECODE=1 python:3-alpine sh -ec '
    pip install -q --root-user-action=ignore --disable-pip-version-check pyyaml
    python tests/chart/check_rendered.py /out/rendered; python -m unittest discover -s scripts/tests; python scripts/pod_values.py render --all --check'
}
for image in alpine/helm:latest ghcr.io/yannh/kubeconform:latest python:3-alpine; do docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image" >/dev/null & done; wait

started=$((started + 1)); part helm docker run --rm --name "$id-helm" -v "$root:/repo:ro" -v "$out/rendered:/out" -w /repo --entrypoint sh alpine/helm:latest tests/chart/helm-checks.sh
started=$((started + 1)); part kubeconform again docker run --rm --name "$id-kubeconform" --user "$(id -u):$(id -g)" -v "$out/schemas:/cache" -v "$root/tests/chart/schemas:/schemas:ro" -v "$out/rendered:/rendered:ro" \
  ghcr.io/yannh/kubeconform:latest -strict -summary -kubernetes-version "$KUBERNETES" -cache /cache \
  -schema-location '/schemas/{{ .ResourceKind }}{{ .KindSuffix }}.json' -schema-location default /rendered &
started=$((started + 1)); part python python_parts &
wait
for name in helm kubeconform python; do echo "--- $name"; cat "$out/part-$name.txt"; done
good="$(cat "$out"/part-*.good 2>/dev/null | grep -c good)"
if [ "$good" = "$started" ]; then echo "STATIC CHECKS: all $started parts are good"; else echo "STATIC CHECKS: only $good of $started parts are good"; exit 1; fi
