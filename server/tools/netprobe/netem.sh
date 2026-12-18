#!/usr/bin/env bash
# Impairs only the traffic between this host and one peer, in both directions (egress through a prio band, ingress
# through ifb0). Needs root.
#   netem.sh set PEER_IP NETEM_ARGS...   e.g. loss 3%  |  delay 30ms 20ms distribution normal  |  loss gemodel 1% 25%
#   netem.sh clear
#   netem.sh show
set -euo pipefail
dev="${NETEM_DEV:-$(ip route show default | awk '{print $5; exit}')}"
clear() {
  tc qdisc del dev "$dev" root 2>/dev/null || true
  tc qdisc del dev "$dev" ingress 2>/dev/null || true
  tc qdisc del dev ifb0 root 2>/dev/null || true
}
case "${1:-}" in
  set)
    peer="$2"; shift 2
    clear
    modprobe ifb numifbs=1
    ip link set ifb0 up
    tc qdisc add dev "$dev" root handle 1: prio bands 4 priomap 1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1
    tc qdisc add dev "$dev" parent 1:4 handle 40: netem "$@"
    tc filter add dev "$dev" parent 1: protocol ip prio 1 u32 match ip dst "$peer/32" flowid 1:4
    tc qdisc add dev "$dev" handle ffff: ingress
    tc filter add dev "$dev" parent ffff: protocol ip prio 1 u32 match ip src "$peer/32" action mirred egress redirect dev ifb0
    tc qdisc add dev ifb0 root netem "$@"
    ;;
  clear) clear ;;
  show) tc -s qdisc show dev "$dev"; tc -s qdisc show dev ifb0 2>/dev/null || true ;;
  *) echo "usage: $0 set PEER_IP NETEM_ARGS... | clear | show" >&2; exit 2 ;;
esac
