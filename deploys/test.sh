#!/usr/bin/env bash
# The gate before production: all backend tests of the project, with exactly the image that will go live.
# Run it in the project's folder: test.sh IMAGE [CONVERTER_IMAGE=...]     The others are images of workers with a Dockerfile of their own.
set -euo pipefail
if [ ! -f deploy/pods/test.sh ]; then
  echo "::error::deploy/pods/test.sh is missing. It must run ALL backend tests with the image it gets (POD-STANDARD.md: the one command that runs all backend tests). Without it nothing goes live."
  [ ! -f deploy/pods/two-copies.sh ] || echo "deploy/pods/two-copies.sh is not enough: it doesn't run the backend tests. Let test.sh call it as one of its parts."
  exit 1
fi
# The project's code must not be able to ask for the sign-in to AWS, so these two names are taken away from it.
# Nothing comes after this line: its result is the result of the gate.
exec env -u ACTIONS_ID_TOKEN_REQUEST_TOKEN -u ACTIONS_ID_TOKEN_REQUEST_URL "${@:2}" bash deploy/pods/test.sh "$1"
