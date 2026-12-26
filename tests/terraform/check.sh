#!/bin/sh
# Checks the Terraform part without any AWS account, inside the image hashicorp/terraform. Started by run.sh.
# The folder is only read. Results go to .test-output/terraform/.
set -u
src=/w; out=/w/.test-output/terraform; work=/tmp/w
mkdir -p "$out/lock" "$TF_PLUGIN_CACHE_DIR" "$work/tests"
cp -R $src/terraform "$work/" && cp -R $src/tests/terraform "$work/tests/" && cp -R $src/apps "$work/"
cd "$work" || exit 1
find . -name '*.auto.tfvars' -delete
rm -f "$out/failed"
export TF_IN_AUTOMATION=1
terraform fmt -check -recursive -diff terraform > "$out/fmt.txt" 2>&1 && terraform fmt -check -recursive -diff tests/terraform >> "$out/fmt.txt" 2>&1 && echo "ok   fmt" || { echo "BAD  fmt"; touch "$out/failed"; }

one() { # $1 name, $2 folder, $3 command after init
  s=$(date +%s)
  ( cd "$2" && terraform init -backend=false -input=false -no-color && sh -c "$3" ) > "$out/$1.txt" 2>&1 && r=ok || { r=BAD; touch "$out/failed"; }
  echo "$r   $1 ($(( $(date +%s) - s )) s)"
}
# First and alone, because it fills the shared provider cache. The others then only read it.
one state-bucket terraform/state-bucket "terraform validate -no-color"
cp terraform/state-bucket/.terraform.lock.hcl tests/terraform/
[ "${LOCKS:-}" = 1 ] && for r in 1-base 2-cluster 3-names; do cp terraform/state-bucket/.terraform.lock.hcl "terraform/production/$r/" 2>/dev/null; done
one 1-base terraform/production/1-base "terraform validate -no-color" &
[ -f terraform/production/2-cluster/main.tf ] && one 2-cluster terraform/production/2-cluster "terraform validate -no-color" &
[ -f terraform/production/3-names/main.tf ] && one 3-names terraform/production/3-names "terraform validate -no-color" &
one tests tests/terraform "terraform test -no-color" &
wait
if [ "${LOCKS:-}" = 1 ]; then
  for r in state-bucket production/1-base production/2-cluster production/3-names; do
    [ -f "terraform/$r/main.tf" ] || continue
    n=$(basename $r)
    ( cd "terraform/$r" && terraform providers lock -platform=linux_arm64 -platform=linux_amd64 -platform=darwin_arm64 -no-color ) > "$out/lock-$n.txt" 2>&1 \
      && cp "terraform/$r/.terraform.lock.hcl" "$out/lock/$n.hcl" && echo "ok   lock $n" || echo "BAD   lock $n"
  done
fi
[ ! -f "$out/failed" ]
