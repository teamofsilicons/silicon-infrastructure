#!/bin/sh
# Runs inside the Helm image, started by static.sh. Writes what the chart makes to /out.
failed=0
one() { # name, values file, more options
  name="$1"; file="$2"; shift 2
  helm lint --strict chart/backend -f "$file" "$@" > /tmp/said 2>&1 || { echo "FAILED lint: $name"; cat /tmp/said; failed=1; return; }
  helm template "$name" chart/backend -n "$name" -f "$file" "$@" > "/out/$name.yaml" 2> /tmp/said || { echo "FAILED template: $name"; cat /tmp/said; rm "/out/$name.yaml"; failed=1; return; }
  echo "ok   lint and template: $name ($(grep -c '^kind:' "/out/$name.yaml") objects)"
}
refused() { # what is wrong, a text the message must contain, options
  what="$1"; text="$2"; shift 2
  if helm template x chart/backend -f tests/chart/cases/smallest.yaml "$@" > /tmp/said 2>&1; then echo "FAILED: the chart accepts $what"; failed=1
  elif ! grep -q "$text" /tmp/said; then echo "FAILED: unclear message for $what:"; cat /tmp/said; failed=1
  else echo "ok   refused: $what"; fi
}
for file in tests/chart/cases/*.yaml; do one "$(basename "$file" .yaml)" "$file"; done
printf 'platform: { region: ap-south-1, registry: registry.example.com, bucketPrefix: example, loadBalancerCidrs: ["10.0.0.0/20"] }\n' > /tmp/platform.yaml
one sample apps/sample/production/values.yaml -f /tmp/platform.yaml
one sample-changed apps/sample/production/values.yaml -f /tmp/platform.yaml --set settings.SAMPLE_GREETING=changed
one sample-back apps/sample/production/values.yaml -f /tmp/platform.yaml --set-json 'migrate.command=[]'
printf 'platform: { loadBalancerCidrs: [] }\n' > /tmp/no-networks.yaml
printf 'practice: true\nplatform: { bucketPrefix: x, dataCidrs: ["10.0.64.0/20"] }\nbuckets: [{ name: a, env: A }]\n' > /tmp/no-s3.yaml
refused "a typing mistake" "sevrer" --set sevrer=1
refused "an image without an image store" "platform.registry is missing" --set platform.registry=
refused "no region" "platform.region is missing" --set platform.region=
refused "no networks for the load balancer" "platform.loadBalancerCidrs is missing" -f /tmp/no-networks.yaml
refused "a practice copy without the networks of the databases" "platform.dataCidrs is missing" --set practice=true
refused "a practice copy without the addresses of S3" "platform.s3Cidrs is missing" -f /tmp/no-s3.yaml
refused "a tag instead of a digest" "digest" --set image.digest=latest
refused "another address in the settings" "comes from files/addresses.yaml" --set settings.SILICON_TING_URL=https://example.com
cp -r chart/backend /tmp/chart; sed -i 's#https://ting\.#https://moved.#; s#moved.teamofsilicons#moved.example#' /tmp/chart/files/addresses.yaml
helm template sample /tmp/chart -n sample -f apps/sample/production/values.yaml -f /tmp/platform.yaml > /out/sample-moved.yaml || failed=1
: > /tmp/chart/files/rds-certificates.txt
if helm template x /tmp/chart -f tests/chart/cases/smallest.yaml > /tmp/said 2>&1 || ! grep -q "missing or empty" /tmp/said; then echo "FAILED: the chart accepts an empty certificate file"; failed=1
else echo "ok   refused: an empty certificate file"; fi
exit "$failed"
