#!/usr/bin/env bash
# Runs probes against the server deployed by tools/deploy/net.sh (in mode netprobe.serve) and copies results here.
#   run.sh setup VM ZONE                                  code, venv and token on a client VM
#   run.sh remote VM ZONE LABEL SECONDS [NETEM_ARGS...]    probe from a client VM, its link to the server impaired
#   run.sh outage VM ZONE LABEL SECONDS AT FOR            probe with every packet dropped from second AT for FOR seconds
#   run.sh local LABEL SECONDS                             probe from this machine
#   run.sh samehost LABEL SECONDS                          client and a plain probe server both on the server VM, over loopback
set -euo pipefail
project="${OPENDIVE_PROJECT:?set the Google Cloud project ID}"
server_vm="${OPENDIVE_VM:?set the server VM name}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(git -C "$here" rev-parse --show-toplevel)"
server_zone="${OPENDIVE_ZONE:-europe-west4-a}"
token_file="${OPENDIVE_TOKEN_FILE:-$HOME/.config/opendive-net/$server_vm.token}"
results="${NETPROBE_RESULTS:-/home/user/workspace/gpu-lab/net/results}"
mkdir -p "$results"

g() { gcloud "$@" --project "$project"; }
on() { local vm="$1" zone="$2"; shift 2; g compute ssh "$vm" --zone "$zone" --quiet --command "$*"; }
server_ip() { g compute instances describe "$server_vm" --zone "$server_zone" --format='value(networkInterfaces[0].accessConfigs[0].natIP)'; }
client_args() { echo "--url https://$(server_ip)/realtime/sd --token-file \$HOME/.config/opendive-net/token"; }
fetch() { g compute scp --zone "$2" --quiet "$1:probe-out/$3.json" "$results/$3.json"; python3 -I "$here/show.py" "$results/$3.json"; }

case "${1:-}" in
  setup)
    vm="$2" zone="$3"
    git -C "$repo" archive --format=tar.gz HEAD server | on "$vm" "$zone" 'set -e
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-venv iproute2 >/dev/null
      rm -rf ~/probe && mkdir -p ~/probe ~/probe-out && tar -xz -C ~/probe
      [ -d ~/venv ] || python3 -m venv ~/venv
      ~/venv/bin/pip install -q ~/probe/server'
    on "$vm" "$zone" 'install -d -m 700 ~/.config/opendive-net && (umask 177 && cat > ~/.config/opendive-net/token)' < "$token_file"
    ;;
  remote)
    vm="$2" zone="$3" label="$4" seconds="$5"; shift 5
    impair=""
    [ $# -gt 0 ] && impair="sudo ~/probe/server/tools/netprobe/netem.sh set $(server_ip) $*;"
    on "$vm" "$zone" "set -e; cd ~/probe/server; $impair trap 'sudo tools/netprobe/netem.sh clear' EXIT
      PYTHONPATH=src:tools ~/venv/bin/python -m netprobe.client $(client_args) --seconds $seconds --label '$label' --out ~/probe-out/$label.json --reconnect >/dev/null"
    fetch "$vm" "$zone" "$label"
    ;;
  outage)
    vm="$2" zone="$3" label="$4" seconds="$5" at="$6" for="$7"
    on "$vm" "$zone" "set -e; cd ~/probe/server; trap 'sudo tools/netprobe/netem.sh clear' EXIT
      (sleep $at; sudo tools/netprobe/netem.sh set $(server_ip) loss 100%; date +%s.%N > ~/probe-out/$label.outage; sleep $for; sudo tools/netprobe/netem.sh clear; date +%s.%N >> ~/probe-out/$label.outage) &
      PYTHONPATH=src:tools ~/venv/bin/python -m netprobe.client $(client_args) --seconds $seconds --label '$label' --out ~/probe-out/$label.json --reconnect >/dev/null; wait"
    g compute scp --zone "$zone" --quiet "$vm:probe-out/$label.outage" "$results/$label.outage"
    fetch "$vm" "$zone" "$label"
    ;;
  local)
    label="$2" seconds="$3"
    python="${PYTHON:-$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/../server/.venv/bin/python}"
    (cd "$repo/server" && PYTHONPATH=src:tools "$python" -m netprobe.client \
      --url "https://$(server_ip)/realtime/sd" --token-file "$token_file" --seconds "$seconds" --label "$label" --out "$results/$label.json" --reconnect >/dev/null)
    python3 -I "$here/show.py" "$results/$label.json"
    ;;
  samehost)
    label="$2" seconds="$3"
    on "$server_vm" "$server_zone" "set -e; cd /opt/opendive/server; mkdir -p /tmp/probe-out
      sudo -u opendive env PYTHONPATH=src:tools /opt/opendive/venv/bin/python -m netprobe.serve --port 8081 --token-file /etc/opendive/token >/tmp/probe-out/samehost-server.log 2>&1 &
      server=\$!; sleep 3
      sudo PYTHONPATH=src:tools /opt/opendive/venv/bin/python -m netprobe.client --url http://127.0.0.1:8081/realtime/sd --token-file /etc/opendive/token \
        --seconds $seconds --label '$label' --out /tmp/probe-out/$label.json >/dev/null
      sudo kill \$server; sudo chmod a+r /tmp/probe-out/$label.json"
    g compute scp --zone "$server_zone" --quiet "$server_vm:/tmp/probe-out/$label.json" "$results/$label.json"
    python3 -I "$here/show.py" "$results/$label.json"
    ;;
  *) sed -n '2,8p' "$0" >&2; exit 2 ;;
esac
