#!/usr/bin/env bash
# Is the project's deploy/pod.yaml right, and can GitHub start the workflows that call ours? Run it in the project's folder.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/pyyaml.sh"
[ -f deploy/pod.yaml ] || { echo "deploy/pod.yaml is missing. The format is explained in scripts/README.md of silicon-infrastructure" >&2; exit 1; }
python3 "$here/../scripts/pod_values.py" check deploy/pod.yaml
python3 "$here/check_callers.py"
