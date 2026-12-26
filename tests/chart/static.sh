#!/usr/bin/env bash
# The checks that need no cluster: helm lint, helm template, kubeconform, the rules in check_rendered.py, and the script's own tests.
# Needs Docker. Run it from anywhere: tests/chart/static.sh
set -uo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd -P)"; cd "$root" || exit 1
out="$root/.test-output/chart"; mkdir -p "$out/rendered"; rm -f "$out"/rendered/*; id="silicon-infra-chart-static-$$"
KUBERNETES="${KUBERNETES:-1.37.4}"; failed=0

docker run --rm --name "$id-helm" -v "$root:/repo:ro" -v "$out/rendered:/out" -w /repo --entrypoint sh alpine/helm:latest tests/chart/helm-checks.sh || failed=1

docker run --rm --name "$id-kubeconform" -v "$root/tests/chart/schemas:/schemas:ro" -v "$out/rendered:/rendered:ro" ghcr.io/yannh/kubeconform:latest \
  -strict -summary -kubernetes-version "$KUBERNETES" -schema-location default \
  -schema-location '/schemas/{{ .ResourceKind }}{{ .KindSuffix }}.json' /rendered & one=$!
docker run --rm --name "$id-python" -v "$root:/repo:ro" -v "$out:/out:ro" -w /repo -e PYTHONDONTWRITEBYTECODE=1 python:3-alpine sh -c '
  pip install -q --root-user-action=ignore --disable-pip-version-check pyyaml &&
  python tests/chart/check_rendered.py /out/rendered && python -m unittest discover -s scripts/tests 2>&1 | tail -3 && python scripts/pod_values.py render --all --check' & two=$!
wait "$one" || failed=1; wait "$two" || failed=1
[ "$failed" = 0 ] && echo "STATIC CHECKS: all good" || echo "STATIC CHECKS: something failed"
exit "$failed"
