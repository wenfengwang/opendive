#!/usr/bin/env bash
# sd_server on a cloud VM, reachable from the internet over HTTPS signaling and UDP media. See README.md.
set -euo pipefail
project="${OPENDIVE_PROJECT:?set the Google Cloud project ID}"
vm="${OPENDIVE_VM:?set the server VM name}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(git -C "$here" rev-parse --show-toplevel)"
zone="${OPENDIVE_ZONE:?set the server VM zone}"
machine="${OPENDIVE_MACHINE:-e2-standard-4}"
ports="${OPENDIVE_UDP_PORTS:-50000-50099}"
tag=opendive-net
token_file="${OPENDIVE_TOKEN_FILE:-$HOME/.config/opendive-net/$vm.token}"

g() { gcloud "$@" --project "$project"; }
on_vm() { g compute ssh "$vm" --zone "$zone" --quiet --command "$1"; }
address() { g compute instances describe "$vm" --zone "$zone" --format='value(networkInterfaces[0].accessConfigs[0].natIP)'; }
state() { g compute instances describe "$vm" --zone "$zone" --format='value(status)' 2>/dev/null || echo MISSING; }
url() { echo "https://$(address)/realtime/sd"; }

firewall() {
  local existing
  existing="$(g compute firewall-rules list --filter="name~^$tag-" --format='value(name)')"
  grep -qx "$tag-signaling" <<<"$existing" || g compute firewall-rules create "$tag-signaling" --network default --direction INGRESS \
    --action allow --rules tcp:443 --source-ranges 0.0.0.0/0 --target-tags "$tag" --description "OpenDive sd_server HTTPS signaling and ACME TLS-ALPN"
  grep -qx "$tag-media" <<<"$existing" || g compute firewall-rules create "$tag-media" --network default --direction INGRESS \
    --action allow --rules "udp:$ports" --source-ranges 0.0.0.0/0 --target-tags "$tag" --description "OpenDive sd_server WebRTC media (ICE host sockets)"
}

token() {
  if [ ! -s "$token_file" ]; then
    install -d -m 700 "$(dirname "$token_file")"
    (umask 177 && python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$token_file")
  fi
  g compute ssh "$vm" --zone "$zone" --quiet --command 'sudo install -m 640 -o root -g opendive /dev/stdin /etc/opendive/token' < "$token_file"
}

push() {
  local commit
  commit="$(git -C "$repo" rev-parse --short "${1:-HEAD}")"
  git -C "$repo" archive --format=tar.gz "$commit" server | g compute ssh "$vm" --zone "$zone" --quiet --command "set -e
    sudo rm -rf /opt/opendive/server.new && sudo install -d -o opendive -g opendive /opt/opendive/server.new
    sudo tar -xz -C /opt/opendive/server.new --strip-components=1 --no-same-owner && echo $commit | sudo tee /opt/opendive/server.new/COMMIT >/dev/null
    sudo chown -R opendive:opendive /opt/opendive/server.new
    sudo -u opendive /opt/opendive/venv/bin/pip install -q /opt/opendive/server.new
    sudo rm -rf /opt/opendive/server && sudo mv /opt/opendive/server.new /opt/opendive/server
    sudo systemctl restart opendive-server"
  echo "deployed $commit"
}

ready() {
  local status=""
  for _ in $(seq 90); do
    status="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$(url)" || true)"
    [ "$status" = 401 ] && { echo "ready: $(url) (TLS verified, token required)"; return 0; }
    sleep 2
  done
  echo "not ready after 180 s (last HTTP status: ${status:-none})" >&2
  return 1
}

case "${1:-}" in
  create)
    firewall
    if [ "$(state)" = MISSING ]; then
      g compute instances create "$vm" --zone "$zone" --machine-type "$machine" --image-family ubuntu-2404-lts-amd64 \
        --image-project ubuntu-os-cloud --boot-disk-size 30GB --tags "$tag" --metadata "opendive-udp-ports=$ports" --labels purpose=opendive-net
    fi
    for _ in $(seq 30); do on_vm true 2>/dev/null && break; sleep 5; done
    tar -C "$here/vm" -czf - . | on_vm 'set -e; rm -rf /tmp/opendive-vm && mkdir /tmp/opendive-vm && tar -xz -C /tmp/opendive-vm && sudo bash /tmp/opendive-vm/setup.sh'
    token
    push
    on_vm 'sudo systemctl restart caddy'
    ready
    ;;
  up)
    [ "$(state)" = RUNNING ] || g compute instances start "$vm" --zone "$zone"
    ready
    ;;
  down) g compute instances stop "$vm" --zone "$zone" ;;
  push) push "${2:-HEAD}"; ready ;;
  token) token; echo "token in $token_file" ;;
  mode)
    shift
    module="${1:?module, such as sd_server or netprobe.serve}"; shift
    printf 'SD_MODULE=%s\nSD_ARGS=%s\n' "$module" "$*" | on_vm 'sudo tee /etc/opendive/server.env >/dev/null && sudo systemctl restart opendive-server'
    ready
    ;;
  status)
    echo "$vm ($zone): $(state)"
    [ "$(state)" = RUNNING ] && { echo "url: $(url)"; on_vm 'cat /opt/opendive/server/COMMIT; cat /etc/opendive/server.env; systemctl is-active opendive-server caddy'; }
    ;;
  url) url ;;
  firewall) firewall ;;
  logs) on_vm "sudo journalctl -u opendive-server -u caddy -n ${2:-80} --no-pager" ;;
  *)
    echo "usage: $0 create|up|down|push [REV]|token|mode MODULE [ARGS]|status|url|firewall|logs [N]" >&2
    exit 2
    ;;
esac
