#!/usr/bin/env bash
# Takes the trial cluster away again: only its own containers, network, volumes and image.
source "$(dirname "$0")/lib.sh"
for name in load rights-a rights-b server a b registry; do docker rm -fv "$C-$name" >/dev/null 2>&1 || true; done
docker network rm "$C-net" >/dev/null 2>&1 || true; docker volume rm "$C-work" >/dev/null 2>&1 || true; docker rmi "$C-tools" >/dev/null 2>&1 || true
echo "the cluster $C is gone"
