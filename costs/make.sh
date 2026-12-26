#!/usr/bin/env bash
# Puts fresh tables into COSTS.md, between the two marks.   costs/make.sh
set -euo pipefail; cd "$(dirname "$0")/.."
table="$(python3 costs/calculate.py us-east-1)"
TABLE="$table" python3 - <<'PY'
import os, re
p = "COSTS.md"; s = open(p).read(); t = os.environ["TABLE"].strip()
s, n = re.subn(r"(<!-- tables -->\n).*?(<!-- end -->)", lambda m: m[1] + t + "\n" + m[2], s, flags=re.S)
assert n == 1; open(p, "w").write(s)
PY
