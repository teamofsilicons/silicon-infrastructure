#!/usr/bin/env bash
# Gives an old server's files to the app's own move-data program in the cluster, and waits for its result.
#
#   COPYFILE_DISABLE=1 tar -C FOLDER -cf - . | move/send-files.sh APP [KUBECTL_CONTEXT]           from this computer
#   LINK=yes move/send-files.sh APP [KUBECTL_CONTEXT] < TWO_LINES                                 the pod fetches the tar itself (fetch.py)
#
# TWO_LINES: a short-lived link to a plain tar in our storage, and the tar's SHA-256. The link stays out of every command and every log. A broken
# connection goes on at the same byte. After a failure of the way itself, start it again: the pod still waits, and holds nothing half.
# The app must be paused and have `move_data` in its settings.yaml. Its pod waits until the files have arrived. They go straight into the pod's own
# disk, as /old, and are gone with the pod: nothing is saved on the way. A SHA-256 on both sides proves that every byte arrived.
# It ends with 0 only when the app's program did. It needs kubectl and python3.
set -euo pipefail; here="$(cd "$(dirname "$0")" && pwd)"; app="${1:?which app?}"; context="${2:-}"; t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT
[ ! -t 0 ] || { sed -n 2,13p "$0"; exit 2; }
k() { kubectl ${context:+--context "$context"} -n "$app" "$@"; }
exec 4<&0 0</dev/null   # the input is only for the pod
pod() { k get pod -l app.kubernetes.io/component=move-data --sort-by=.metadata.creationTimestamp -o jsonpath="{.items[-1:].$1}" 2>/dev/null || true; }
echo "$app: waiting for its move-data pod"
for _ in $(seq 300); do name="$(pod metadata.name)"; [ -n "$(pod 'status.initContainerStatuses[0].state.running.startedAt')" ] && break; name=""; sleep 1; done
[ -n "$name" ] || { echo "STOPPED: no pod waits for files. Is $app paused, with move_data in its settings.yaml?"; exit 1; }
# Passes everything on and notes the SHA-256 of what went through.
send='import hashlib, os, sys
h = hashlib.sha256()
try:
    while d := sys.stdin.buffer.read(1 << 20): h.update(d); sys.stdout.buffer.write(d)
    sys.stdout.flush()
except BrokenPipeError: os._exit(1)      # the other side has said why
open(sys.argv[1], "w").write(h.hexdigest())'
receive='import hashlib, os, sys, tarfile
class Input:
    h, size = hashlib.sha256(), 0
    def read(self, n=-1):
        d = sys.stdin.buffer.read(n); self.h.update(d); self.size += len(d); return d
if os.listdir("/old"): sys.exit("there are files already")
i, files = Input(), 0
with tarfile.open(fileobj=i, mode="r|") as t:
    for m in t:
        if os.path.basename(m.name).startswith("._"): sys.exit("a Mac put extra files into this tar. Make it with: COPYFILE_DISABLE=1 tar ...")
        t.extract(m, "/old", filter="data"); files += m.isfile()
while i.read(1 << 20): pass
print(i.h.hexdigest(), files, i.size)'
if [ "${LINK:-}" = yes ]; then   # fetch.py compares the SHA-256 itself
  k exec -i "$name" -c old-files -- python3 -c "$(cat "$here/fetch.py")" /old <&4 > "$t/got" || { echo "STOPPED: the files did not arrive. The line above says why"; exit 1; }
  read -r got files size < "$t/got"; echo "$got" > "$t/sent"
else
  python3 -c "$send" "$t/sent" <&4 | k exec -i "$name" -c old-files -- python3 -c "$receive" > "$t/got"
  read -r got files size < "$t/got"
fi
[ -n "$got" ] && [ "$got" = "$(cat "$t/sent")" ] || { echo "STOPPED: the files did not arrive whole. Delete the pod $name and see move/README.md"; exit 1; }
echo "$app: $files files ($size bytes) arrived whole. Its program starts"
k exec "$name" -c old-files -- touch /old/.complete
while :; do phase="$(pod status.phase)"; case "$phase" in Succeeded|Failed) break;; esac; sleep 2; done
for part in $(k get pod "$name" -o jsonpath='{.spec.initContainers[1:].name} {.spec.containers[0].name}'); do echo "--- $part"; k logs "$name" -c "$part" --tail=40 2>&1 || true; done
[ "$phase" = Succeeded ] && echo "$app: ITS DATA IS IN PLACE" || { echo "$app: FAILED. Its server stays off. The lines above say why"; exit 1; }
