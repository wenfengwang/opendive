# Across the public internet: cloud deployment, network measurements, and reliability fixes (net)

[Roadmap](sota-plan.md) · [Status](STATUS.md) · [Deployment scripts](../../server/tools/deploy/README.md) · [Measurement tools](../../server/tools/netprobe/) · [Hardware verification](../../server/tools/macverify/)

Date: 2026-12-18. Code before the fixes: `21bde8d`. After the fixes: `87813e0` (Section 5.2) and the final version `6660edb` (Section 5.3; subsequent commits changed only tools and documentation).

## 1. Findings

- **The previous hardware test never crossed the public internet.** The server and client ran on the same Mac and connected over loopback. All previous scorecards were also based on single-machine runs.
- **The cloud deployment is ready, with one-command startup and shutdown** (`server/tools/deploy/net.sh`). HTTPS signaling uses a Let's Encrypt certificate for the public IP (no domain or DNS changes) and token authentication. The server advertises its public address and restricts media to UDP 50000-50099. Only tcp:443 and that UDP range are open. Clients behind NAT can connect directly without STUN. Networks that block all outbound UDP require TURN, which in turn requires configurable ICE servers in the client. We did not add that support in this round.
- **On a clean internet path, only the travel time changed** (US East to the Netherlands, 89 ms round trip). Video and audio arrived about 40 ms later, command round trips took an extra 89 ms, and connection setup took 0.85 s (0.15 s on one machine). There were no stalls, audio gaps, or lost commands.
- **Packet loss caused serious problems before the fixes.** After a frame was lost, the server fed the model a mix of old and new images until the next keyframe. At 10% loss, the image was wrong for 7 s out of 120 s; at 1%–3%, this happened zero to once per minute, for about 20 frames each time. Unrecoverable packets froze video for over 1 s. The longest command delays were 1.5–2.3 s. Each lost audio packet cost an extra packet and delayed subsequent audio by another 300 ms. **We fixed all of these** (separate server commits with tests, Section 6). At 1%–10% loss, we saw 0 incorrect frames, no stalls over 1 s, and roughly half the tail latency for commands and audio.
- **Outages:** Sessions survived outages under 30 s, but decisions made during an outage reached the Mac in a burst on recovery, up to 10 s late. The engine now stops making decisions after 1 s without audio. Longer outages require the client to reconnect. The server now lets new sessions displace old ones that have stopped receiving audio and closes sessions that never connect.
- **Hardware verification: 12/12 checks passed.** The real OpenDive client on an InstaBox Mac connected to the cloud server over the public internet. We verified three tasks by checking their results on the Mac, plus user takeover, speech, and automatic reconnection after a 41 s outage (2.8 s after we lifted the block). Median command round-trip time was 114 ms. We reused the morning's unexpired Mac lease rather than opening a new one. Any additional charges are pending invoice confirmation.
- **Not covered:** TURN, error correction for lost audio packets, and a public-internet run with a model to check the engine's outage protection (automated tests only). We documented the changes needed for GPU deployment (Section 8) but did not start a GPU machine.

## 2. How the previous hardware test connected

In the 12-18 InstaBox hardware test (macverify), the server and client ran on **the same Mac**. `run.sh` started `macverify.serve --port 8080`, and the client connected to `http://127.0.0.1:8080/realtime/sd`. The server log showed that ICE selected the candidate pair `192.0.2.1 → 192.0.2.1` (the Mac's own address at both ends). **No public internet, no NAT, no TLS.** All previous scorecards (eval1 and others) also ran the client, desktop, and model on one machine. The statement in STATUS that “the Mac is behind NAT, outbound UDP works, the server needs publicly reachable UDP or TURN, and latency is unmeasured” was an inference at the time. This round was the first actual measurement.

## 3. Architecture

```
Mac client ──HTTPS 443──▶ Caddy (Let's Encrypt IP certificate) ──▶ sd_server 127.0.0.1:8080 (token auth)
           ◀════ UDP 50000-50099: WebRTC (media, RTCP, data channel), direct to the sd_server ICE port ════▶
```

| Component | Implementation | Rationale |
| --- | --- | --- |
| Signaling | Caddy 2.11 reverse-proxies to sd_server on loopback; only 443 is open for signaling | Caddy obtains and renews certificates automatically; sd_server never handles them |
| Certificate | Let's Encrypt IP address certificate (`shortlived` profile, 160 hours, renewed by Caddy about every two days). Validation uses TLS-ALPN on 443; 80 stays closed. `default_sni` is set to the public IP because clients connecting by IP omit SNI | No domain or DNS changes. Let's Encrypt began issuing IP certificates for general use in 2026-01. The public IP can change on each boot, so a startup service rewrites the configuration with the new IP. Caddy gets a new certificate in about 10 s |
| Authentication | One random bearer token (32 bytes), compared in constant time. Diagnostics and hardware verification endpoints also require it. The server refuses to start on a non-loopback address without a token | Previously, diagnostics accepted any token, and anyone could start a session with the server running on `--host 0.0.0.0` without a token |
| NAT traversal | `--public-address` replaces the private address of the host candidate in the answer with the public address (GCP uses one-to-one NAT with unchanged ports). `--udp-ports 50000-50099` binds ICE sockets only in this range | With the server publicly reachable, a client behind any NAT need only be able to send outbound UDP. It sends connectivity checks to the server, which learns the client's public mapping from the checks (a peer-reflexive candidate). **No STUN server is needed**, saving the STUN lookup round trip on each connection |
| Firewall | Only tcp:443 and udp:50000-50099, and only on machines with the `opendive-net` network tag | Each session uses one UDP port; 100 ports allow 100 concurrent sessions |
| One-command startup and shutdown | `server/tools/deploy/net.sh create / up / down / push / mode` | See the deployment README |

**TURN: why we did not run our own relay and when we would need one.** TURN (relaying over TCP or TLS on 443) is needed only when the client's network blocks all outbound UDP, as some corporate and hotel networks do. In `LiveWebRTCSession.swift`, the real client hard-codes an empty ICE server list (`config.iceServers = []`). Using TURN would require changing the client, for example to read ICE servers from the signaling answer or an environment variable. That falls outside the server work. The server itself has a public address and does not need TURN. We verified that GCP supports hairpinning to the machine's own public IP, so coturn could eventually run alongside sd_server on the same machine, with tcp:3478 (or 5349 for TLS) and the coturn relay port range open, and `turn:<IP>:3478?transport=tcp` configured on the client. This remains pending client support for ICE server configuration.

## 4. Measurement method

**Machines (staging project, all e2-standard-4 with 4 vCPUs):**

| Role | Machine | Location | Round trip to server (measured by RTCP) |
| --- | --- | --- | --- |
| Server | lab-net-a | europe-west4-a (Netherlands, same zone as lab-gpu-a) | — |
| Client 1 | lab-net-b | us-east4-c (Virginia, US, the owner's time zone) | About 89–91 ms |
| Client 2 | Local machine (not in staging) | us-west1-b (Oregon, US), private address only, outbound via Cloud NAT | About 139 ms |
| Same-machine direct connection | A second probe server on lab-net-a; client connects to 127.0.0.1, no TLS, no public address advertised | — | About 2 ms |

A deny rule between the two measurement machines (`opendive-net-deny-internal-udp`) ensured that media crossed the public internet rather than the private VPC. The local machine, behind Cloud NAT with only host candidates, gave us a real client-behind-NAT case. It connected directly.

**Probes (`server/tools/netprobe/`):**

- Server, `netprobe.serve`: sd_server with a scripted backend that sends a `computer.sleep 0` command every 0.2 s. For each decoded video frame, it logs the frame number (16 squares drawn by the client in the upper left), arrival time, and image correctness. It logs audio gaps (duration of silence inserted after packet loss), late packets, capture-to-availability audio latency (one sample per second), the send and acknowledgment times for each command, and connection state changes.
- Client, `netprobe.client`: the same signaling and WebRTC configuration as the macOS client (H.264, Opus, negotiated data channel 0). It sends 1200×752 video at 15 frames/s and a 48 kHz sine wave. The video has a gradient background, frame-number squares, and a strip of black and white squares that moves 7 pixels per frame, producing several packets per frame like a scrolling screen. It acknowledges commands immediately and follows the client's reconnect schedule (after 1, 2, and 4 s). **We changed the encoder to emit keyframes only on request, like the Mac.** By default, aiortc emits one every 250 frames and restarts the encoder with a keyframe on a 10% bitrate change, masking problems after packet loss.
- Image correctness: a repeated frame number (old image shown again), a mismatch between the moving strip and the frame number (blocks from old frames), or a large deviation in the static background all count as an “incorrect frame.” On a clean link, the median strip error was 0 and the maximum was 0.2 (threshold 20).
- Impairments: `netem.sh` on the client machine impaired packets to and from the server **in both directions at once** (outbound via a prio queue, inbound via ifb0). Conditions were random loss at 1%, 3%, and 10%; burst loss (Gilbert-Elliott, 1% probability of entering the bad state and 30% of leaving it, about 3% average loss in bursts of about 3 packets); jitter (normally distributed delay of 20±15 ms each way, causing reordering); and outages (100% loss for 3, 10, and 45 s).
- Clocks: for cross-machine latency we subtracted wall-clock timestamps. Both machines synchronized to the GCP metadata server's NTP service (`chronyc` showed microsecond-scale offsets).
- Limitations: the probe client uses aiortc, not libwebrtc on the Mac. Congestion control, retransmission, and keyframe responses differ. Google's backbone is very clean, so we could only simulate home Wi-Fi problems with netem. Most conditions had just 1 run of 60 s. That yields hundreds or thousands of frame and command samples, but only zero to a few events such as an unrecoverable packet loss per run. Comparisons of those events are directional only.

## 5. Results

Raw data is in `/home/user/workspace/gpu-lab/net/results/` (one JSON file per run, with per-frame and per-command records). `server/tools/netprobe/table.py` generated the tables. Each row below represents a 60 s run (about 860 frames, 280 commands, and 3000 audio packets). The probe server used a scripted backend with no model, **on a CPU machine with no GPU involved**.

### 5.1 Clean links: overhead of the public internet (before the fixes, `726bafc`/`21bde8d`; the fixes did not affect clean links and the numbers stayed the same)

| Path | Round trip (RTCP, ms) | Signaling: TLS handshake complete / answer received / data channel open (ms) | Video: capture to server availability, median/p95 (ms) | Audio: capture to server availability, median/p95 (ms) | Command round trip, median/p95 (ms) |
| --- | --- | --- | --- | --- | --- |
| Same-machine direct (lab-net-a loopback, no TLS) | 2 | — / 103 / 152 | 25 / 36 | 68 / 70 | 1 / 6 |
| US East → Netherlands (lab-net-b → lab-net-a) | 89 | 184 / 378 / 845 | 59 / 66 | 110 / 111 | 89 / 94 |
| US West behind Cloud NAT → Netherlands (local machine → lab-net-a) | 139 | 282 / 519 / 1228 | 103 / 145 | 132 / 151 | 136 / 150 |

Connection setup times (clean links, one sample per run): in 13 runs from US East to the Netherlands, median time to data channel open was 845 ms (793–1231). In 8 runs from US West behind NAT to the Netherlands, the median was 1273 ms (1184–1505). The 1 same-machine run took 152 ms. We discarded one additional signaling sample that hung after an SSH disconnect.

- **The public internet added only the travel time.** Video and audio arrived about half a round trip later (+35–42 ms from US East to the Netherlands), and commands took one extra round trip (89 ms). There were no stalls, gaps, incorrect frames, or lost commands on clean links. That adds about 0.1 s from end of speech to action on the transatlantic path and about 0.15 s from US West.
- **Connection setup took about 5 round trips** (TCP, TLS 1.3, signaling request, ICE plus DTLS, SCTP): 0.85 s from US East to the Netherlands and 1.2 s from US West. Generating the answer on the server took about 0.1 s (103 ms even on the same machine), the only part independent of distance.
- The local machine had only a private address and connected through Cloud NAT on the first try without STUN, confirming that NAT traversal worked.

### 5.2 Loss and jitter: before and after the fixes (US East → Netherlands, simultaneous impairments in both directions)

Before: `21bde8d`. After: `87813e0` (in this set, the data channel still had a 200 ms retransmission floor and each lost audio packet still cost an extra packet; see Section 6. Section 5.3 has the final numbers). An “incorrect frame” is an image the server passes to the model with stale content, either a whole old image or blocks from an old frame. “Server → client” measures the time from the server sending a command to the client receiving it. The round trip also includes the acknowledgment from the probe client (aiortc, 1 s retransmission floor). The real Mac uses libwebrtc's own stack for acknowledgments.

| Condition | Version | Video stalls >1 s (count) | Incorrect frames (count, seconds displayed) | Video latency p95 (ms) | Audio gaps (s/60 s) | Audio latency p95 (ms) | Commands, server → client p95/max (ms) | Command round trip p95/max (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| No impairment | Before | 0 | 0 (0.0) | 65 | 0.00 | 111 | 48/50 | 93/95 |
| No impairment | After | 0 | 0 (0.0) | 66 | 0.00 | 111 | 48/50 | 94/95 |
| 1% loss | Before | 1 | 19 (0.2) | 69 | 1.24 | 240 | 48/737 | 96/783 |
| 1% loss | After | 0 | 0 (0.0) | 76 | 1.36 | 114 | 47/269 | 95/784 |
| 3% loss (run 1) | Before | 0 | 0 (0.0) | 153 | 4.12 | 332 | 734/940 | 781/1474 |
| 3% loss (run 1) | After | 0 | 0 (0.0) | 153 | 2.86 | 165 | 48/246 | 643/984 |
| 3% loss (run 2) | Before | 1 | 18 (0.13) | 154 | 3.30 | 306 | 535/936 | 780/1392 |
| 3% loss (run 2) | After | 0 | 0 (0.0) | 214 | 2.58 | 130 | 51/336 | 580/784 |
| 10% loss | Before | 7 | 316 (15.69) | 613 | 11.64 | 346 | 938/1548 | 1090/1688 |
| 10% loss | After | 0 | 0 (0.0) | 287 | 12.06 | 190 | 246/446 | 1183/1987 |
| Burst loss (about 3%, bursts of about 3) | Before | 1 | 28 (1.33) | 153 | 2.58 | 236 | 546/1136 | 782/1181 |
| Burst loss (about 3%, bursts of about 3) | After | 0 | 0 (0.0) | 154 | 2.66 | 150 | 245/736 | 581/1091 |
| 20±15 ms jitter + 3% loss | Before | 0 | 0 (0.0) | 232 | 3.42 | 342 | 601/1012 | 854/1144 |
| 20±15 ms jitter + 3% loss | After | 0 | 0 (0.0) | 239 | 3.10 | 182 | 98/302 | 665/1047 |

- **Incorrect frames were the worst problem before the fixes.** When a reference frame went missing, subsequent frames still depended on it for decoding. The number in the upper left repeated, and old blocks appeared in the moving strip. The Mac encoder sends keyframes only on request. aiortc asked just once, so if the request or the returning keyframe was lost, the image stayed wrong. At 10% loss, 316 frames were incorrect in 60 s, leaving the model with the wrong image for 15.7 s. At 1%–3%, this happened zero to once per minute, about 20 frames each time. After the fix, the count was 0 in every condition.
- **Stalls:** Previously, if a packet could not be recovered, the receiver waited for 1 s of new video to accumulate before giving up, stalling for 1.1–1.2 s. With repeated retransmission requests, there were no stalls over 1 s at 1%–3% loss. At 10% loss the longest was 0.6 s (previously 7 exceeded 1 s). The trade-off is a short pause to wait for a keyframe instead of displaying incorrect frames. At 10% loss, pauses totaled 7.9 s (previously 29.6 s).
- **Commands:** Maximum server → client delay fell from 737 to 269 ms at 1% loss, from 940 to 246/336 ms at 3%, and from 1548 to 446 ms at 10%. Round-trip times still had a long tail (maximum 0.8–1 s at 3% loss), largely because of the 1 s retransmission floor on the probe client's acknowledgment path.
- **Audio:** The fraction of audio missing roughly tracked packet loss (no retransmission or Opus forward error correction). The fix reduced latency after a loss: p95 fell from 240 to 114 ms at 1% loss, from 306–332 to 130–165 ms at 3%, and from 346 to 190 ms at 10%.
- **Jitter** (20±15 ms each way, with reordering): no audio packets were discarded for arriving late. Video latency was about 230 ms at p95. The results with an additional 3% loss are shown above.

### 5.3 Final version: longer runs with packet loss and higher jitter

Before: `21bde8d`. After: `6660edb` (all fixes, 400 ms data channel retransmission floor, no extra audio packet discarded).

| Condition | Version | Video stalls >1 s (count) | Incorrect frames (count, seconds displayed) | Total stall time (s) | Video latency p95 (ms) | Audio gaps (s) | Audio latency median/p95 (ms) | Commands, server → client p95/max (ms) | Command round trip p95/max (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 3% loss, 180 s | Before | 2 | 17 (0.17) | 3.92 | 156 | 9.98 | 106/307 | 535/1340 | 781/1385 |
| 3% loss, 180 s | After | 0 | 0 (0.0) | 3.06 | 154 | 6.46 | 86/167 | 245/847 | 582/1092 |
| 10% loss, 120 s | Before | 12 | 209 (7.02) | 38.12 | 562 | 21.12 | 266/345 | 937/2340 | 1404/2477 |
| 10% loss, 120 s | After | 0 | 0 (0.0) | 14.98 | 286 | 13.58 | 106/189 | 446/848 | 1090/1842 |
| 20±15 ms jitter | Before | 0 | 0 (0.0) | 0.0 | 111 | 0.00 | 130/156 | 92/114 | 167/212 |
| 20±15 ms jitter | After | 0 | 0 (0.0) | 0.0 | 112 | 0.00 | 107/128 | 90/105 | 166/182 |
| 40±30 ms jitter | Before | 0 | 0 (0.0) | 0.0 | 160 | 0.00 | 152/194 | 130/155 | 244/287 |
| 40±30 ms jitter | After | 0 | 0 (0.0) | 0.0 | 163 | 0.02 | 136/185 | 139/176 | 247/297 |

- At 3% and 10% loss, the final version had **no incorrect frames and no stalls over 1 s** (previously 2 in 180 s and 12 in 120 s). At 10% loss, total video stall time fell from 38.1 to 15.0 s.
- Once the receiver stopped discarding an extra audio packet, gaps fell from 9.98 to 6.46 s at 3% loss (in 180 s) and from 21.1 to 13.6 s at 10% loss (in 120 s), roughly matching the loss rates. Each audio packet was also released one packet interval earlier, **cutting clean-link audio latency by about 20 ms** (median 130→107 ms in the 20 ms jitter condition).
- The trade-off: at 40±30 ms jitter, there was 1 audio gap of 20 ms. A packet arrived more than 160 ms late and was treated as lost. Previously, with 320 ms of buffering, there were 0 gaps.
- Raising the data channel retransmission floor from 200 to 400 ms gave a maximum server → client delay of 847 ms at 3% loss (246–336 ms with the 200 ms floor), still well below the original 1340 ms. We chose the conservative value to avoid conflicts with the Mac's 200 ms delayed acknowledgments.

### 5.4 Outages and session recovery

| Outage | Version | Did the session survive? | Commands sent during outage but delivered only after recovery | Longest delay (s) | Incorrect frames after recovery | Reconnection |
| --- | --- | --- | --- | --- | --- | --- |
| 3 s | Before | Yes | 17 | 4.0 | — | Not needed |
| 10 s | Before | Yes | 47–48 | 10.1 | 67 | Not needed |
| 10 s | After | Yes | 47 (scripted backend, see below) | 10.1 | 0 | Not needed |
| 45 s | Before | Both ends disconnected at about 29 s when ICE consent checks failed. The server closed the session, discarding the 128 commands sent during the outage | — | — | — | The client started reconnecting at 28.9 s, but the network was still down. The signaling request hung for 20 s. The new session was ready 4.5 s after the outage ended |

- Sessions survived outages under 30 s, but **decisions made during the outage reached the Mac in a burst on recovery**, up to 10 s late. The Mac's action gate checks only whether a user takeover, drawing operation, or screen switch has intervened, not how old a command is. It would therefore execute these commands. Fix: since the client continuously sends audio, the engine stops making decisions (skips units) after 1 s without audio. The first unit after recovery hears only its own 0.25 s of audio. The probe server uses a scripted backend that bypasses the engine, so the table still shows 47 commands after the fix. An automated test verified the engine fix: no inference during 2.5 s without audio, and only one unit of audio for the first inference after recovery. We did not test this with a model over the public internet.
- In the 45 s outage, the old session stayed open until consent timed out (about 30 s). With a session limit (1 for the MiniCPM backend), a client reconnecting before then would keep getting “server busy” and give up after three retries. Fix: at capacity, a session with no audio for more than 5 s yields its slot.

## 6. Fixes (net branch, separate commits with tests)

| Commit | Observed problem | Change | Test |
| --- | --- | --- | --- |
| `4e66a41` | The server advertised only a private address and used random ports, preventing clients from reaching the cloud deployment. Diagnostics accepted any token. With `--host 0.0.0.0` and no token, anyone could open a session | `--public-address`, `--udp-ports`, `--token-file`, `--max-sessions`; token checks for diagnostics; constant-time comparison; token required on non-loopback listeners | `test_public_access.py` (13 tests) |
| `02635cd` | Closed sessions stayed in the session table, each retaining frame and audio ring buffers and an engine. The table grew with every reconnect on a public server | Remove each session from the table when it closes | Same as above |
| `4744581` | Packet loss caused incorrect frames and stalls over 1 s. Lost keyframe or retransmission requests were never retried | `VideoRecovery` requests missing packets again up to 5 times, at intervals based on measured retransmission time (1.2 times the median, 40–500 ms). After aiortc gives up on a frame (sends a PLI), it withholds all decoded frames until a keyframe arrives, requesting another keyframe every 0.6 s. Media stats report withheld frames, keyframe requests, and retransmission counts | `test_loss_recovery.py`: retry and stop conditions, intervals that adapt to measured time, waiting for a keyframe and repeating requests. **End to end: drop every packet of one frame, including retransmissions; frame numbers delivered by the server must increase strictly.** Without the fix, frame 20 repeated and the test failed |
| `7871eb6`, `6660edb` | The data channel used RFC 4960 retransmission timers (minimum 1 s, initial 3 s). Losing a command meant waiting over 1 s. At 10% loss the data channel took 4.9 s to open | Initial 500 ms, floor 400 ms, matching libwebrtc's dcsctp on the Mac. The floor must exceed the peer's maximum delayed acknowledgment of 200 ms. Section 5.2 shows the initial trial with a 200 ms floor | Drop a command's first transmission; the retransmission arrives within 0.8 s (1.01 s without the fix) |
| `237a6db` | After one lost audio packet, subsequent audio waited for 16 packets (320 ms) before release | Use an 8-packet audio jitter buffer (maximum wait 160 ms), keeping aiortc's 4-packet prefetch for reordering | Wait at most 8 packets after a loss; verify the receiver uses this buffer |
| `c4f6b71` | aiortc also discarded the packet preceding each lost packet because it waited for the next packet to mark an Opus packet complete. Each loss cost 40 ms | `AudioJitterBuffer`: treat each Opus packet as a complete frame | Drop 1 packet, 2 consecutive packets, alternate packets, or 15 consecutive packets. All remaining packets are released in order |
| `a1fbbcd` | Decisions made during outages arrived in a burst on recovery (5.4) | After 1 s without audio, the engine skips units (`stalled_units`). On recovery it listens only to the current unit | No inference during a 2.5 s audio outage; no more than two units of audio on the first inference after recovery (fails without the fix) |
| `87813e0` | With a session limit, the old session blocked a reconnecting client for 30 s (5.4) | At capacity, a session with no audio for 5 s yields its slot | With a limit, silent sessions yield; active sessions do not |
| `c60cc2c` | Hardware verification revealed that sessions requested by the client but never connected (retries with UDP blocked) stayed open indefinitely on the server, holding media ports. The aiortc answerer has no timeout for waiting for client connectivity checks | Close the session if the data channel has not opened within 30 s | A session that only sends a request and never connects closes within a 0.5 s test timeout. Connected sessions are unaffected. Reproduced on real hardware and confirmed closure |
| `e8c6038`, `914c90a` | Once closed sessions were removed from the table, diagnostics and an older test modified the table during iteration | Iterate over a copy | Existing tests |

**Unresolved items for later:**

- No error correction for lost audio packets. Opus sent by libwebrtc can carry forward error correction, but aiortc's decoder does not use it. The missing fraction of audio matches the packet loss rate, in 20 ms chunks. Speech recognition receives audio with gaps.
- A reconnect request during an outage can hang until the network recovers (20 s in this run). That is the client's HTTP request timeout, outside the server's control. The server creates new sessions as requests arrive.
- Commands already sent before the engine stops making decisions (within the first 1 s of an outage) still arrive late on recovery. Preventing that would require a client change to discard stale commands based on their capture timestamps.
- Generating the answer takes about 0.1 s on the server for every connection. We did not investigate why.
- The video fix uses internal aiortc 1.17 interfaces, as does the existing sender report reader. Recheck them when upgrading aiortc. `pyproject.toml` already restricts aiortc to 1.17.x.

## 7. Hardware verification procedure (implemented and checked entirely offline before renting a Mac)

`server/tools/macverify/public.sh` (one local command; renting a Mac requires approval and costs about $12 or more):

1. Server: `net.sh up` (start the machine and wait for HTTPS) → `net.sh push` (deploy the current commit) → `net.sh mode macverify.serve --record ... --media-log 5` (the macverify server: an empty script plus `/macverify/*` test endpoints, which also require the token).
2. Rental: `remote.py create` (InstaBox `macos` template, accepting the 24-hour minimum lease) → `wait`. On exit, the script calls `delete` regardless of success or failure, then reads the lease and charges for the month into `lease.json`.
3. Upload `macos/` and `server/tools/macverify/` (`git archive`). Upload the token as a file to `~/.opendive-token` on the Mac (0600). The token never appears in exec commands because InstaBox saves exec history.
4. On the Mac: `mac-public.sh setup` (cliclick, sox, BlackHole virtual audio device, skip onboarding, mute announcements) → `build-client.sh` (use the 26.5 SDK if only Command Line Tools are available) → `mac-public.sh start <SIGNALING_URL> ~/.opendive-token` (grant TCC permissions, launch the client with the development server variables, click Start, then click Allow on the first session's prompt to bypass the system window picker).
5. Locally, `remote.py check` prints PASS/FAIL for each check and writes `report.json`. Checks cover the session and SDP (answer selects Constrained High H.264 `640c1f`), media (video resolution and 48 kHz audio), ping from the Mac to the server, basic commands (draw a label, move, clear, sleep), and **three tasks verified on the Mac**: click the desktop, create and name a folder, then verify with `test -d`; open TextEdit via Spotlight, type “OpenDive [public internet] ok 123” (brackets mark the English gloss of the two Chinese characters), and read it back with AppleScript; open Calculator, compute 12*34, copy the result, and check that `pbpaste` returns 408. Further checks cover command capture time after 30 s of a static screen, takeover (move the mouse with cliclick during command execution; the next command should be skipped), speech (`say` into the microphone via BlackHole, measuring the level received by the server), and **automatic reconnection after a 40 s outage** (use pf on the Mac to block UDP to the server, lift the block, wait for a new session, and send another command).
6. Cleanup: stop the client, collect the client log, startup screenshot, server log (check for InvalidStateError), and event records, and calculate command round-trip times. Results go to `/home/user/workspace/gpu-lab/net/mac/<TIMESTAMP>/`.

### Hardware verification results (2026-12-18, code `375d93e`, scripted server backend, no model)

**The real OpenDive client connected to the cloud server over the public internet for the first time: all 12 checks passed.** The InstaBox Mac ran macOS 26.6.2 (public egress in the US, 101 ms ping round trip to the Netherlands) and connected to `https://203.0.113.1/realtime/sd`:

| Check | Result |
| --- | --- |
| HTTPS and token | macOS accepted the Let's Encrypt IP certificate (URLSession omits SNI when connecting by IP, so `default_sni` took effect). Token authentication passed |
| Session and SDP | Passed. The answer selected Constrained High H.264 (`640c1f`, confirming the compat fix on real hardware) |
| Media | 1200×752 video and 48 kHz audio arrived, with capture times based on sender reports |
| Basic commands | All 4 succeeded. **Median command round trip: 114 ms (8 commands, 106–212)**, about 5–13 ms of execution time beyond ping |
| Task: create a folder | Click desktop → ⌘⇧N → type name → Return. `test -d` confirmed success. No `opendive_frontmost` rejection (confirming the compat post-click wait on real hardware). Commands completed in 1.8 s |
| Task: type in TextEdit | Open TextEdit via Spotlight, type “OpenDive [public internet] ok 123” (brackets mark the English gloss of the two Chinese characters), and read it back with AppleScript. Exact match. Commands completed in 5.4 s (143 s for the full check because the verification script's first AppleScript access to TextEdit was slow, not because of the network) |
| Task: Calculator | Copying the result of 12*34 yielded 408. **Finding: when a single `computer.text` command contained multiple characters, Calculator received only the first** (the display showed 1; TextEdit received them all). The task passed with one command per key. This is an interaction between the client's typing method and Calculator, not a network problem. Logged for the client team |
| Static screen | After 30 s with no screen changes, the command's capture time used `still_since_capture` (confirming the compat fix on real hardware) |
| Takeover | Moving the mouse with cliclick during command execution made the next click return `skipped/user_input` |
| Speech | `say` fed the microphone via BlackHole; the server received an RMS level of 2656 |
| Reconnection after outage | pf on the Mac blocked UDP to the server for 41 s. The client detected connection failure and reconnected automatically. A new session was usable **2.8 s** after the block was lifted, and the command succeeded. The server closed the session from the reconnect attempt during the block after 30 s (fix from this round, Section 6, `c60cc2c`). No InvalidStateError in the logs |

Verification exposed a missing server timeout for **sessions that never connect**. During the first hardware run, a reconnect attempt while UDP was blocked left a session in ICE checks for over 4 minutes, holding a media port. We fixed this in Section 6. We also committed four script fixes: InstaBox now requires Idempotency-Key for creation, exec has a 600 s limit so long jobs need background execution and polling, immediate deletion requires `now=true`, and `mac-public.sh` looked up the application path before compilation and failed.

**Lease and charges:** This sandbox (`m_agriuqyoznqqsiuxwdoyfdf65y`) was created at 17:46:20Z and deleted at 18:53:15Z (UTC) under the morning macverify run's unexpired Mac lease (lease 251, started at 09:51:04Z, billed through 12-19 09:51:04Z at $0.5/hour under the minimum term). **No new lease was opened.** The InstaBox API reported $4.07 in macOS charges for the month (8.15 Mac-hours, accruing hourly to the $12 minimum at lease end). The API indicated 0 additional charges for this run, pending confirmation on the invoice. Raw results are in `/home/user/workspace/gpu-lab/net/mac/run3/` (report.json, client log, server log and event records, screenshots, and speech audio).

## 8. GPU deployment considerations

1. **Network and authorization:** Use only the isolated network provided in advance by the administrator and GPU resources authorized for use. Before deployment, confirm approval for the access required by HTTPS signaling and WebRTC media. If the prerequisites are not met, ask the administrator to handle them rather than changing firewall rules yourself.
2. **Deployment:** Follow the [deployment instructions](../../server/tools/deploy/README.md) to verify the administrator-provided host, region, media port range, and service permissions. Deploy only within the authorized scope.
3. **Backend settings:** New machines default to `--backend protocol`, which sends no actions. Running the native model requires GPU dependencies in the service's Python environment and explicit selection of a trusted local model and training export. See the [deployment instructions](../../server/tools/deploy/README.md).
4. **Concurrency limit:** The native service runs only one session at a time per process. At capacity, an old session that has received no audio for over 5 s yields its slot so the client can reconnect after changing networks.
5. **Model ports:** The model runs inside the `sd_server` process. No additional model port needs to be opened.
6. **Region:** The example GPU machine is in the Netherlands. The measured round trip was about 90 ms from US East and about 140 ms from US West. Each action step adds one round trip (half for the image upload and half for the command download). For US users, use the same GPU model in us-central1 or a GPU in the eastern US.
7. **Shutdown:** After using the GPU machine, stop it with `net.sh down`. Its public IP will change on the next boot. The client needs the new address from `net.sh url` (a fixed address requires reserving a static IP or using a domain, subject to separate approval).

## 9. Machines, costs, and firewall rules

- lab-net-a (europe-west4-a, e2-standard-4) and lab-net-b (us-east4-c, e2-standard-4) were created for this round. Both were stopped at the end (TERMINATED, disks retained).
- Firewall rules (all retained, only for the `opendive-net` network tag): `opendive-net-signaling` (ingress, tcp:443, 0.0.0.0/0), `opendive-net-media` (ingress, udp:50000-50099, 0.0.0.0/0), `opendive-net-deny-internal-udp` (ingress, deny udp, source 10.128.0.0/9, priority 1000, for measurement only).
- No GPU machines, other machines, other projects, or production systems were touched. No DNS changes.
- Tests: the full suite on branch `net` had 563 passes and 1 skip (533 existing tests, 30 new). Under high machine load, two `test_cascade_e2e` tests and clock-related tests in `test_media` fail intermittently. The failures also reproduced on sd-server (1 failure in 4 runs of the same test, and failures in all 3 runs), independent of this branch.
