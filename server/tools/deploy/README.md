# Deploying sd_server on a public IP (staging VM)

Run `sd_server` on a cloud VM with an external IP address so OpenDive clients on home or office networks can connect directly. See `docs/plan/network.md` for the design and measurements.

## Architecture

```
Mac client ──HTTPS 443──▶ Caddy (Let's Encrypt IP certificate) ──▶ sd_server 127.0.0.1:8080 (token authentication)
           ◀──UDP 50000-50099 (WebRTC media and data channels, directly to sd_server)──▶
```

- **Signaling:** Caddy requests a Let's Encrypt certificate for the external IP itself (`shortlived` profile, valid for 160 hours, automatically renewed by Caddy). No domain name or DNS changes are needed. Validation uses TLS-ALPN on port 443, so port 80 stays closed. Clients connect to `https://<external IP>/realtime/sd`. When macOS connects by IP without sending SNI, `default_sni` selects this certificate.
- **Authentication:** `sd_server --token-file /etc/opendive/token` accepts only this bearer token, using a constant-time comparison. The diagnostics endpoints also require it. The token lives at `~/.config/opendive-net/<vm>.token` locally (0600) and `/etc/opendive/token` on the VM (0640, root:opendive). The scripts never print it.
- **NAT traversal:** The server has an external IP via GCP's one-to-one NAT. `--public-address` replaces the private address in the answer with the external address. `--udp-ports` limits media ports to the range open in the firewall. Clients only need outbound UDP. No STUN server is necessary because the server learns the client's public mapping from the client's connectivity checks. If the client network blocks all outbound UDP, TURN is required; see `docs/plan/network.md`.
- **Boot:** The external IP can change on each boot. At startup, `opendive-boot.service` reads the external IP from instance metadata and writes `/etc/opendive/address.env` and `/etc/caddy/Caddyfile`. Caddy then requests a certificate for the new IP (about 10 seconds). No manual steps are needed after stopping and restarting the VM. `./net.sh url` gives the new address.

## Usage

Before running `net.sh`, `../netprobe/run.sh` or `../macverify/public.sh`, specify the Google Cloud project and server instance. The scripts exit immediately if either variable is unset or empty.

```bash
export OPENDIVE_PROJECT='<project ID>'
export OPENDIVE_VM='<server instance name>'
```

All gcloud commands pass `--project` explicitly rather than using the default project. `OPENDIVE_ZONE` defaults to `europe-west4-a`; export it explicitly if using another zone. At creation time, set `OPENDIVE_MACHINE` (default `e2-standard-4`) and `OPENDIVE_UDP_PORTS` (default `50000-50099`) to choose the machine type and media ports.

**New VMs default to protocol testing only** (`sd_server --backend protocol`). They can negotiate connections, receive media and expose diagnostics, but do not load a model or send desktop actions to the client. The script does not overwrite an existing `/etc/opendive/server.env`. Check `./net.sh status` before deploying new code. Legacy configurations such as empty arguments, script replay or cascade will fail at startup rather than switch modes automatically. For network testing only, set that file to two lines, `SD_MODULE=sd_server` and `SD_ARGS=--backend protocol`, when updating the code.

| Command | What it does |
| --- | --- |
| `./net.sh create` | Creates any missing firewall rules and VM, installs Python, Caddy and the services, generates and installs the token, deploys the current commit and waits for HTTPS to become available. |
| `./net.sh up` | Starts the VM, waits until it is ready and prints the address. |
| `./net.sh down` | Stops the VM (`TERMINATED`), retaining the disk and configuration. |
| `./net.sh push [commit]` | Deploys the current or specified commit via `git archive` and restarts the service. |
| `./net.sh mode MODULE [args]` | Switches services: `mode sd_server --backend protocol` (protocol only), `mode netprobe.serve` (measurements) or `mode macverify.serve` (verification on a real Mac). |
| `./net.sh status` / `url` / `logs [N]` | Shows status, the signaling URL, or service and Caddy logs. |
| `./net.sh token` | Reinstalls the local token on the VM. |

`ready` means only that a POST to the signaling URL without a token passes certificate validation and returns 401. It does not mean a model is deployed or can operate the computer correctly.

To run the [native service](../../README.md) on a GPU VM, first install the model dependencies in the service's Python environment. Confirm that the `opendive` user can read the trusted local model and the matching training export. Then run `./net.sh mode sd_server --backend native --model /models/base --native-checkpoint /models/export` (substitute the actual remote directories; the layout and stride must match the export). Neither the default CPU VM nor the deployment scripts provide these prerequisites. Each process accepts only one session at a time. If model loading fails, the service does not fall back to protocol mode.

To connect from a real Mac, run `open --env OPENDIVE_SIGNALING_URL=https://<IP>/realtime/sd --env OPENDIVE_DEV_TOKEN=<token> OpenDive.app`.

## Firewall rules (only for VMs with the `opendive-net` network tag)

| Rule | Direction | Action | Source | Purpose |
| --- | --- | --- | --- | --- |
| `opendive-net-signaling` | Ingress | Allow tcp:443 | 0.0.0.0/0 | HTTPS signaling and certificate validation (TLS-ALPN) |
| `opendive-net-media` | Ingress | Allow udp:50000-50099 | 0.0.0.0/0 | WebRTC media (one port per session, 100 sessions) |
| `opendive-net-deny-internal-udp` | Ingress | Deny udp | 10.128.0.0/9 | Measurements only: forces media between the two measurement VMs over the public internet rather than the private VPC network. |

SSH uses the project's existing `default-allow-ssh` rule.

## Files on the VM

The VM contains `/opt/opendive/server` (deployed code, with the commit ID in `COMMIT`), `/opt/opendive/venv`, `/etc/opendive/{token,server.env,address.env}` and `/etc/caddy/Caddyfile`. The services are `opendive-boot`, `opendive-server` and `caddy`. The source files are in `vm/`. You can run `vm/setup.sh` repeatedly.
