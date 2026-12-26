#!/usr/bin/env bash
# Python's YAML package, if this machine doesn't have it: a fixed version with known fingerprints.
set -euo pipefail
python3 -c 'import yaml' 2>/dev/null || python3 -m pip install --quiet --disable-pip-version-check --break-system-packages \
  --require-hashes --only-binary :all: --requirement "$(dirname "${BASH_SOURCE[0]}")/requirements.txt"
