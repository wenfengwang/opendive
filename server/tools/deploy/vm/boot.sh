#!/usr/bin/env bash
# Each boot: the external IP may change on every start, so the announced address and the certificate's name follow it.
set -euo pipefail
md() { curl -sf -H Metadata-Flavor:Google "http://metadata.google.internal/computeMetadata/v1/instance/$1"; }
public="$(md network-interfaces/0/access-configs/0/external-ip)"
ports="$(md attributes/opendive-udp-ports || echo 50000-50099)"
printf 'PUBLIC_ADDRESS=%s\nUDP_PORTS=%s\n' "$public" "$ports" > /etc/opendive/address.env
sed "s/@PUBLIC_ADDRESS@/$public/g" /opt/opendive/Caddyfile.in > /etc/caddy/Caddyfile
