#!/bin/sh
# Checks everything about Terraform. No AWS account needed:
#   tests/remote.sh --out .test-output/terraform -- 'sh tests/terraform/run.sh'
# LOCKS=1 in front also writes the provider lock files again (after a version change).
mkdir -p .test-output/terraform
docker volume create silicon-infra-tf-cache > /dev/null
exec docker run --rm --name "silicon-infra-tf-check-$$" -e TF_PLUGIN_CACHE_DIR=/cache/plugins -e LOCKS="${LOCKS:-}" -v silicon-infra-tf-cache:/cache -v "$PWD":/w \
  --entrypoint sh hashicorp/terraform:1.17.3 /w/tests/terraform/check.sh
