#!/usr/bin/env bash
# Runs as root on the VM, from a directory holding the files of tools/deploy/vm/. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3-venv python3-dev curl gnupg debian-keyring debian-archive-keyring apt-transport-https iproute2
if ! command -v caddy >/dev/null; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --batch --yes --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
  apt-get install -y -q caddy
fi
id opendive >/dev/null 2>&1 || useradd --system --home-dir /opt/opendive --shell /usr/sbin/nologin opendive
install -d -o opendive -g opendive /opt/opendive
install -d -m 750 -o root -g opendive /etc/opendive
install -m 755 boot.sh /opt/opendive/boot.sh
install -m 644 Caddyfile.in /opt/opendive/Caddyfile.in
install -m 644 opendive-boot.service opendive-server.service /etc/systemd/system/
install -d /etc/systemd/system/caddy.service.d
install -m 644 caddy-after-boot.conf /etc/systemd/system/caddy.service.d/opendive.conf
[ -f /etc/opendive/server.env ] || printf 'SD_MODULE=sd_server\nSD_ARGS=--backend protocol\n' > /etc/opendive/server.env
[ -d /opt/opendive/venv ] || sudo -u opendive python3 -m venv /opt/opendive/venv
systemctl daemon-reload
systemctl enable opendive-boot.service opendive-server.service caddy.service
systemctl restart opendive-boot.service
