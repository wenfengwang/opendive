#!/usr/bin/env bash
# The real OpenDive client on a rented InstaBox Mac against sd_server on the public staging VM (tools/deploy), end to end.
# Costs money: a Mac lease is at least 24 hours (about $12), so run it only with approval. The Mac is deleted when this
# script exits, whatever happened, unless MACVERIFY_KEEP_ON_FAILURE is set and a step failed (then it deletes itself 6 h
# after creation). MACVERIFY_REUSE=1 runs everything on the Mac already recorded in ~/.config/opendive-net/mac.json. Results go to $MACVERIFY_OUT (default /home/user/workspace/gpu-lab/net/mac/<time>).
set -euo pipefail
project="${OPENDIVE_PROJECT:?set the Google Cloud project ID}"
vm="${OPENDIVE_VM:?set the server VM name}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(git -C "$here" rev-parse --show-toplevel)"
deploy="$repo/server/tools/deploy/net.sh"
zone="${OPENDIVE_ZONE:-europe-west4-a}"
token_file="${OPENDIVE_TOKEN_FILE:-$HOME/.config/opendive-net/$vm.token}"
out="${MACVERIFY_OUT:-/home/user/workspace/gpu-lab/net/mac/$(date -u +%Y%m%dT%H%M%SZ)}"
remote() { python3 -I "$here/remote.py" "$@"; }
mkdir -p "$out"

[ -n "${MACVERIFY_REUSE:-}" ] || remote create
finish() {
  local status=$?
  if [ "$status" != 0 ] && [ -n "${MACVERIFY_KEEP_ON_FAILURE:-}" ]; then
    echo "failed ($status); the Mac is kept for a retry by hand and deletes itself 6 h after creation: python3 -I $here/remote.py delete" >&2
    return
  fi
  remote exec "~/opendive/server/tools/macverify/mac-public.sh stop" || true
  sleep 5
  "$deploy" logs 3000 > "$out/server.log" 2>&1 || true
  remote delete || true
  remote lease > "$out/lease.json" || true
  cat "$out/lease.json" || true
}
trap finish EXIT
trap 'echo "failed at line $LINENO: $BASH_COMMAND" >&2' ERR
remote wait
git -C "$repo" archive --format=tar.gz HEAD macos server/tools/macverify > "$out/opendive-mac.tgz"
remote put "$out/opendive-mac.tgz" /tmp/opendive-mac.tgz
remote exec "rm -rf ~/opendive && mkdir -p ~/opendive && tar -xzf /tmp/opendive-mac.tgz -C ~/opendive && sw_vers"
remote put "$token_file" /tmp/opendive-token
remote exec "install -m 600 /tmp/opendive-token ~/.opendive-token && rm /tmp/opendive-token"
remote exec "~/opendive/server/tools/macverify/mac-public.sh setup" --timeout 1800 > "$out/setup.log" 2>&1
remote exec "~/opendive/server/tools/macverify/build-client.sh" --timeout 1800 > "$out/build.log" 2>&1

"$deploy" up
"$deploy" push
"$deploy" mode macverify.serve --record /opt/opendive/macverify-events.jsonl --media-log 5
url="$("$deploy" url)"
ip="$(gcloud compute instances describe "$vm" --zone "$zone" --project "$project" --format='value(networkInterfaces[0].accessConfigs[0].natIP)')"
remote exec "~/opendive/server/tools/macverify/mac-public.sh start $url ~/.opendive-token" --timeout 300
remote check --url "$url" --token-file "$token_file" --out "$out/report.json" --server-ip "$ip" | tee "$out/check.txt"
mac_home="$(remote exec 'echo $HOME')"
remote get "$mac_home/macverify-logs/client.log" "$out/client.log" || true
remote get "$mac_home/macverify-logs/after-start.png" "$out/after-start.png" || true
gcloud compute ssh "$vm" --zone "$zone" --project "$project" --quiet --command "sudo cat /opt/opendive/macverify-events.jsonl" > "$out/events.jsonl"
remote rtt "$out/events.jsonl" | tee "$out/rtt.json"
