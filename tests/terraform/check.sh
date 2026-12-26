#!/bin/sh
# Checks the Terraform part without any AWS account, inside the image hashicorp/terraform. Started by run.sh.
# The folder is only read. Results go to .test-output/terraform/.
set -u
src=/w; out=/w/.test-output/terraform; work=/tmp/w
mkdir -p "$out/lock" "$TF_PLUGIN_CACHE_DIR" "$work/tests"
cp -R $src/terraform "$work/" && cp -R $src/tests/terraform "$work/tests/" && cp -R $src/apps "$work/"
cd "$work" || exit 1
find . -name '*.auto.tfvars' -delete
rm -f "$out"/*.txt "$out"/lock/* "$out/passed"; started=0
export TF_IN_AUTOMATION=1
terraform fmt -check -recursive -diff terraform > "$out/fmt.txt" 2>&1 && terraform fmt -check -recursive -diff tests/terraform >> "$out/fmt.txt" 2>&1 && { echo "ok   fmt"; echo fmt >> "$out/passed"; } || echo "BAD  fmt"
started=1
# AWS takes only some characters in the texts of a firewall, no apostrophe for example. `terraform plan` doesn't notice, only `apply` fails.
if bad=$(find terraform -name '*.tf' | xargs awk '
  /^resource "(aws_security_group|aws_security_group_rule|aws_vpc_security_group_[a-z_]+)"/ { inside = 1 }
  /^}/ { inside = 0 }
  inside && /^ *description *= *"/ { t = $0; sub(/^[^"]*"/, "", t); sub(/"[^"]*$/, "", t); gsub(/[$][{][^}]*[}]/, "x", t); gsub(/[]A-Za-z0-9 ._:\/()#,@[+=&;{}!$*-]/, "", t); if (t != "") print FILENAME ":" FNR ": " t }' 2>&1) && [ -z "$bad" ]; then echo "ok   texts of firewalls"; echo texts >> "$out/passed"; else echo "BAD  texts of firewalls, AWS refuses these characters:"; echo "$bad"; fi
started=$((started + 1))

one() { # $1 name, $2 folder, $3 command after init
  s=$(date +%s)
  ( cd "$2" && terraform init -backend=false -input=false -no-color && sh -c "$3" ) > "$out/$1.txt" 2>&1 && { r=ok; echo "$1" >> "$out/passed"; } || r=BAD
  echo "$r   $1 ($(( $(date +%s) - s )) s)"
}
# First and alone, because it fills the shared provider cache. The others then only read it.
one state-bucket terraform/state-bucket "terraform validate -no-color"; started=$((started + 1))
one backups terraform/backups "terraform validate -no-color"; started=$((started + 1))
cp terraform/state-bucket/.terraform.lock.hcl tests/terraform/
[ "${LOCKS:-}" = 1 ] && for r in 1-base 2-cluster 3-names 4-checker 5-functions 6-sign-ins 7-helper 8-small-server 9-checker 10-beetle 11-uploads 12-small-files; do cp terraform/state-bucket/.terraform.lock.hcl "terraform/production/$r/" 2>/dev/null; done
for r in 1-base 2-cluster 3-names 4-checker 5-functions 6-sign-ins 7-helper 8-small-server 9-checker 10-beetle 11-uploads 12-small-files; do
  [ -f "terraform/production/$r/main.tf" ] || continue
  one $r "terraform/production/$r" "terraform validate -no-color" & started=$((started + 1))
done
one tests tests/terraform "terraform test -no-color" & started=$((started + 1))
wait
if [ "${LOCKS:-}" = 1 ]; then
  for r in state-bucket production/1-base production/2-cluster production/3-names production/4-checker production/5-functions production/6-sign-ins production/7-helper production/8-small-server production/9-checker production/10-beetle production/11-uploads production/12-small-files; do
    [ -f "terraform/$r/main.tf" ] || continue
    n=$(basename $r)
    ( cd "terraform/$r" && terraform providers lock -platform=linux_arm64 -platform=linux_amd64 -platform=darwin_arm64 -no-color ) > "$out/lock-$n.txt" 2>&1 \
      && cp "terraform/$r/.terraform.lock.hcl" "$out/lock/$n.hcl" && echo "ok   lock $n" || echo "BAD   lock $n"
  done
fi
# Counted, so that a part that died without a word is a failure too.
passed=$(wc -l < "$out/passed"); echo "$passed of $started passed"; [ "$passed" -eq "$started" ]
