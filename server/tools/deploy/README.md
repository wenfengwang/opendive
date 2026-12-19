# sd_server 公网部署（staging 云主机）

把 `sd_server` 放到一台有外网 IP 的云主机上，让家里或办公室网络里的 OpenDive 客户端直接连。设计和实测数字在 `docs/plan/network.md`。

## 结构

```
Mac 客户端 ──HTTPS 443──▶ Caddy（Let's Encrypt 的 IP 证书）──▶ sd_server 127.0.0.1:8080（令牌鉴权）
          ◀──UDP 50000-50099（WebRTC 媒体和数据通道，直连 sd_server）──▶
```

- **信令**：Caddy 用外网 IP 本身申请 Let's Encrypt 证书（`shortlived` 档，160 小时有效，Caddy 自动续），不需要域名，不改任何 DNS；验证走 443 上的 TLS-ALPN，所以 80 不开。客户端连 `https://<外网IP>/realtime/sd`，macOS 不带 SNI 访问 IP 时由 `default_sni` 选中这张证书。
- **鉴权**：`sd_server --token-file /etc/opendive/token`，只接受这个 bearer 令牌（常量时间比较）；诊断接口同样要令牌。令牌在本机 `~/.config/opendive-net/<机器名>.token`（0600），机器上 `/etc/opendive/token`（0640，root:opendive），脚本不打印它。
- **NAT 穿透**：服务端有外网 IP（GCP 的一对一 NAT），`--public-address` 把应答里的内网地址换成外网地址，`--udp-ports` 把媒体端口限定在防火墙开的范围里。客户端只要能往外发 UDP 就能连，不需要 STUN（服务端从客户端的连通性检查里学到它的公网映射）；客户端网络完全不让 UDP 出去时要 TURN，见 `docs/plan/network.md`。
- **开机**：外网 IP 每次开机可能变。`opendive-boot.service` 开机时从元数据读外网 IP，写 `/etc/opendive/address.env` 和 `/etc/caddy/Caddyfile`，Caddy 再为新 IP 申请证书（约 10 秒）。所以停机再开机不用做任何事，`./net.sh url` 给出新地址。

## 用法

运行 `net.sh`、`../netprobe/run.sh` 或 `../macverify/public.sh` 前，先指定 Google Cloud 项目和服务端实例。任一变量未设置或为空，脚本都会立即退出。

```bash
export OPENDIVE_PROJECT='<项目 ID>'
export OPENDIVE_VM='<服务端实例名>'
```

所有 gcloud 命令都显式带 `--project`，不使用默认项目。`OPENDIVE_ZONE` 默认是 `europe-west4-a`，使用其他可用区时也要显式导出。建机时可用 `OPENDIVE_MACHINE`（默认 `e2-standard-4`）和 `OPENDIVE_UDP_PORTS`（默认 `50000-50099`）指定机型和媒体端口。

**新机默认只测协议**（`sd_server --backend protocol`）：能协商连接、接收媒体和查看诊断，不加载模型，不向客户端发桌面操作。脚本不会覆盖已有的 `/etc/opendive/server.env`。部署新代码前检查 `./net.sh status`；旧的空参数、脚本回放、级联等配置会启动失败，不会自动改用别的模式。若只做网络测试，在更新代码时将该文件设为两行 `SD_MODULE=sd_server` 和 `SD_ARGS=--backend protocol`。

| 命令 | 做什么 |
| --- | --- |
| `./net.sh create` | 建防火墙规则和机器（已有就跳过），装 Python、Caddy 和服务，生成并装令牌，部署当前提交，等到 HTTPS 可用 |
| `./net.sh up` | 开机并等到可用（打印地址） |
| `./net.sh down` | 停机（TERMINATED，磁盘和配置保留） |
| `./net.sh push [提交]` | 把当前提交（或指定提交，`git archive`）部署上去并重启 |
| `./net.sh mode MODULE [参数]` | 换服务：`mode sd_server --backend protocol`（仅协议）、`mode netprobe.serve`（测量用）、`mode macverify.serve`（真机复验用） |
| `./net.sh status` / `url` / `logs [N]` | 状态、信令地址、服务和 Caddy 的日志 |
| `./net.sh token` | 重新把本机令牌装到机器上 |

`ready` 仅表示不带令牌 POST 信令地址时证书校验通过且返回 401，不说明模型已经部署或能正确操作电脑。

要在 GPU 机运行[原生服务](../../README.md)，先为服务使用的 Python 环境准备模型依赖，确认 `opendive` 用户能读到可信的本机模型和配套训练导出，再执行 `./net.sh mode sd_server --backend native --model /models/base --native-checkpoint /models/export`（路径换成远端真实目录，布局和步长须与导出一致）。默认 CPU 机和部署脚本都不提供这些条件。每个进程同时只接一局；模型加载失败不会改用协议模式。

客户端（真机）这样连：`open --env OPENDIVE_SIGNALING_URL=https://<IP>/realtime/sd --env OPENDIVE_DEV_TOKEN=<令牌> OpenDive.app`。

## 防火墙规则（只对网络标签 `opendive-net` 的机器）

| 规则 | 方向 | 放行 | 来源 | 用途 |
| --- | --- | --- | --- | --- |
| `opendive-net-signaling` | 入 | tcp:443 | 0.0.0.0/0 | HTTPS 信令，证书验证（TLS-ALPN） |
| `opendive-net-media` | 入 | udp:50000-50099 | 0.0.0.0/0 | WebRTC 媒体（每个会话一个端口，100 个会话） |
| `opendive-net-deny-internal-udp` | 入 | 拒绝 udp | 10.128.0.0/9 | 只为测量：让两台测量机之间的媒体走公网，不走 VPC 内网 |

SSH 用项目已有的 `default-allow-ssh`。

## 机器上的文件

`/opt/opendive/server`（部署的代码，`COMMIT` 记提交号）、`/opt/opendive/venv`、`/etc/opendive/{token,server.env,address.env}`、`/etc/caddy/Caddyfile`，服务 `opendive-boot`、`opendive-server`、`caddy`。`vm/` 是这些文件的来源，`vm/setup.sh` 可重复执行。
