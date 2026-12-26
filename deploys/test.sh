#!/usr/bin/env bash
# The gate: the project's own backend test, with exactly the image that will go live. Run it in the project's folder: test.sh IMAGE
set -euo pipefail
for test in deploy/pods/test.sh deploy/pods/two-copies.sh ""; do [ -z "$test" ] || [ ! -f "$test" ] || break; done
if [ -z "$test" ]; then
  echo "::error::This project has no deploy/pods/test.sh and no deploy/pods/two-copies.sh. Without a test nothing goes live."
  exit 1
fi
echo "running $test"
# The project's code must not be able to ask for the sign-in to AWS, so these two names are taken away from it.
env -u ACTIONS_ID_TOKEN_REQUEST_TOKEN -u ACTIONS_ID_TOKEN_REQUEST_URL timeout 1500 bash "$test" "$1"
