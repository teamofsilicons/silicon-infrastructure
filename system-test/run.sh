#!/usr/bin/env bash
# Starts and tests all backends on this machine: ./run.sh both | up | test hook dm | measure | talks | status | findings | logs hook 80 | down
# Needs Docker, the images sst/<app>:<commit> and their pods/<app>.yaml (system-test.yml makes both). Everything it starts has the label system-test=1.
set -uo pipefail; cd "$(dirname "$0")"; mkdir -p results pods
if [ "${1:-}" = clean ]; then
  docker ps -aq --filter label=system-test=1 | xargs -r docker rm -fv >/dev/null
  docker volume ls -q --filter name='^sst-' | xargs -r docker volume rm >/dev/null; docker network rm sst >/dev/null 2>&1; exit 0
fi
# --internal: no way to the internet, so nothing here can reach a live server. The range looks public, because Accounts sends no messages to private addresses.
docker network inspect sst >/dev/null 2>&1 || docker network create --internal --subnet 11.77.0.0/16 --gateway 11.77.0.1 --label system-test=1 sst >/dev/null || exit 1
docker build -q -t sst-runner -f runner/Dockerfile . >/dev/null || exit 1
docker rm -f sst-runner >/dev/null 2>&1
docker create --name sst-runner --label system-test=1 --network sst --ip 11.77.0.9 --memory 1g -e SST_COPIES="${SST_COPIES:-1}" -e SST_PRIVATE="${SST_PRIVATE:-}" \
  -v /var/run/docker.sock:/var/run/docker.sock -v sst-state:/state -v sst-ca:/ca -v sst-door:/door -v sst-pgtls:/pgtls sst-runner "$@" >/dev/null || exit 1
docker start -a sst-runner; e=$?
docker cp -q sst-runner:/results/. results/ 2>/dev/null; docker rm -f sst-runner >/dev/null 2>&1
exit "$e"
