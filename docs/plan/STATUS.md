# 进度日志（只追加）

## 2026-12-18
- 方案落地（sota-plan.md）。P0 启动：基准测试台、开源模型调研、修"说完了吗"裁判缺陷，三个子 agent 并行。

- 12-18 owner 授权向上游推送：sd-server、explore-b-elements、explore-c-zoom 已推到 origin（分支，不是 main）。

- 12-18 合并 fix-judge：裁判判"没说完"的草稿静音满 2.5 秒照样放行（--turn-patience，默认 2.5，off 为旧行为）。测试 269 过。代价：只说半句就停的情况 2.5 秒后会照半句执行（推算，没测）。默认值待 GPU 验证：用基准测试台的 S3 和 fix-judge 里的 patience_gpu.sh 比 off 与 2.5。

- 12-18 合并 scout（开源模型与社区调研，docs/plan/scout-2026-12-18.md）。结论：没有开源模型能同时听和操作电脑；先试路线 B 的组合一（Qwen3-ASR + Qwen3.8-27B 关思考 + Holo + 反射层），再加全双工前台成路线 A。核实了 SGLive 原文：说完到首个动作 0.74-1.06 秒（4090 机器，6 个任务），无成功率；修正了调研里对 SGLive 硬件的描述。
- 12-18 派出：cascade 分支（路线 B 后端实现，无 GPU）、gpu-lab（GPU 环境准备和首次实测，结束必须停机）。bench 仍在做。

- 12-18 合并 cascade：路线 B 后端（--backend cascade）。全套 405 项过（原 269 + 新增 136），仅假识别和假执行服务验证，未上 GPU。待 GPU 验证：三个服务同卡显存（估约 76 GB）、关思考是否生效、说完到首行指令的分解、文字裁判正确率、取消是否真停、闭环冒烟、反射层误触发。测试收尾偶见 asyncio InvalidStateError 噪声，待查。

- 12-18 gpu-lab 完成（报告在 ~/workspace/gpu-lab/REPORT.md，不在仓库）：Qwen3.8-27B-FP8 + Qwen3-ASR + Holo 同卡 78 GB。单步：Qwen3.8 整步 382 ms（MTP 299 ms）、点中 79/80；Qwen3-Omni 168 ms、点中 78/80，ScreenSpot 88/96 对 87/96。结论：单步上 Qwen3.8 不更准、慢一倍多；价值要看多步闭环。机时 45 分钟，四台全部 TERMINATED。
- 决定：级联后端的执行器做成可换（Qwen3.8 或 Qwen3-Omni，都是 OpenAI 兼容接口）；基准测试台合并后，第一轮成绩单跑三组：旧默认 Qwen3-Omni、级联+Qwen3.8(MTP)、级联+Qwen3-Omni 执行器。

- 12-18 合并 bench（S1/S2/S3 测试台与统一入口 run_scorecard，SCOREBOARD 骨架）。全套 430 项过。测试台自检：脚本直点下限 4 ms（10,778 样本）；不含模型的整条管线下限约 243 ms（引擎 0.25 秒一个单元加执行器点击后固定等 0.14 秒；单元改 0.1 秒后 184 ms），所以要量 ≤300 ms 这档，得先改这两处。S2 扩到 45 种任务×中英文=90，顺手修了 xdotool 打中文丢最后一个字（之前 explore-h/i 的中文结果受影响，影响大小没重量）。命令语言新增 drag/release（只加不改）。OSWorld：本机无硬件虚拟化，只作外部对照，工作量约 7-11 人日，暂缓。待确认：默认提示词"命令成功就回答 none"在 S1 上可能点一次就停；提示词没教拖动。
- 下一步：eval1（GPU 评测 #1）：同一套成绩单跑三组，旧默认 Qwen3-Omni、级联+Qwen3.8(MTP)、级联+Qwen3-Omni 执行器。

- 12-18 待办：用 InstaBox 验证真实 Mac 客户端。当时受账户套餐限制，尚未开展验证。

- 12-18 合并 macverify（InstaBox 真机验证，docs 之外的报告在 ~/workspace/macverify/，REPORT 全文在子 agent 回复里）。**真 OpenDive 客户端首次连上我们的服务端，五个验证点全过**：①WebRTC 握手和数据通道 ②H.264 1200x752 约 15 fps 加 Opus 48 kHz 到达服务端 ③点击、流式打字（含中文）、回车、快捷键、滚动、画标签在 Mac 上真实执行并回执 ④接管（cliclick 和 VNC 移鼠标）后命令回 skipped/user_input，客户端发"用户刚动过鼠标"通知 ⑤语音经 BlackHole 虚拟声卡到服务端，与原句频谱相关 0.909（未做识别核对）。客户端补丁很小：设置 OPENDIVE_SIGNALING_URL 和 OPENDIVE_DEV_TOKEN 时连该地址并跳过 ChatGPT 检查。Mac：macOS 26.6.2，SIP 关，sudo 免密，可直接写 TCC.db 授予屏幕录制/辅助功能/麦克风；只有 CLT 时要用 SDK 26.5 才能编译（全量约 25 秒）；444 个客户端测试过。花费约 $12（24 小时最低租期，待账单确认），机器已删除。
- 发现的客户端与服务端配合问题（待修，派 compat 子 agent）：1 点击切换 app 后立刻打字被拒（opendive_frontmost），加 300 ms 等待就好；2 静止画面客户端不发帧，服务端不能把"没新帧"当断流，指令的画面时间可能是 140 秒前；3 用户说完 15 秒内服务端必须有事件，否则客户端报"没有回应"；4 H.264 客户端要 High，服务端回 Baseline；5 客户端被杀时服务端关连接两次抛 InvalidStateError（和测试收尾的噪声可能是同一处）。
- 从 Mac 连云上 GPU 服务端：Mac 在 NAT 后，出站 UDP 可用，服务端侧需要公网可达 UDP 或 TURN。延迟没量。

- 12-18 事故：两个 Opus 子 agent（eval1、compat）中途因模型额度用尽失败（HTTP 403，"免费套餐本月 托管服务 模型额度用尽"，发送的模型是 claude-opus-5-5）。试了 Sonnet 能正常起子 agent，所以改用 Sonnet 接手：eval1（GPU 评测进程仍在 lab-gpu-a 上跑，前任 09:07:51Z 开机，8 小时上限到 17:07Z）和 compat（分支已有 4 个提交加一批未提交修改）。注意：此后子 agent 一律用 model sonnet，直到 Opus 额度恢复；记忆里"所有工作用 Opus"的规则暂时无法满足。

- 12-18 Opus 额度已解除（owner 通知，探测子 agent 通过）。新派子 agent 恢复用 opus；eval1 和 compat 的 Sonnet 接手者继续跑，审核时加严（尤其评测分析部分）。

- 12-18 合并 compat（Sonnet 接手完成，我审过并自己跑测试：451 项全过，收尾噪声消失）：①点击后键盘命令前补 200 ms sleep（扣掉已过时间，不报给模型）②静止画面：用视频流的 RTCP 发送报告证明"这段时间没发新帧"，才把最新帧的采集时间标为报告时间减 0.5 秒（basis still_since_capture），否则仍用真实采集时间；"等首帧"告警只在一帧都没收到时才响 ③模型听到但沉默且 5 秒无事件时发 input.accepted 作心跳（客户端当空操作并复位 15 秒计时）④H.264 应答改 Constrained High ⑤连接只关一次（Session.close 不再取消自己，pc.close 加 shield）。隐患：静止画面逻辑读了 aiortc 私有属性 _RTCRtpReceiver__rtx_ssrc，升级 aiortc 会碎；0.5 秒发送延迟是假设值。仍需真机复验：点击后立刻打字不再 opendive_frontmost；静止 30 秒后指令的采集时间接近当前；说完后模型不动作不弹"没有回应"；真客户端 SDP 里 video 为 640c1f；杀客户端后服务端无 InvalidStateError。级联后端一步超过 15 秒仍会触发"没有回应"（有意留的）。
- 12-18 eval1 完成（报告 docs/plan/eval1.md，数字追加在 SCOREBOARD.md）：三组各 270 局任务完成、六项全双工行为、反应速度、S4、低开销配置。**任务完成：级联 + Qwen3.8（MTP）71% [65%, 76%]，旧默认 49%，级联 + Omni 50%**；主要差别是做完收手（Qwen3.8 自己会回答 none）。反应速度默认配置三组都约 490 毫秒中位（被引擎单元和执行器固定等待锁住，分不出模型），都达到 G1。全双工行为没有一组达到 G1：改口 0/16（设计上 0.5 秒放行，来不及听到改口），画面快速变化最好的是旧默认 11/15、级联 + Qwen3.8 6/15。识别错词是级联最大损失（整句准确约 73%，听对 80% 成功、听错 45%）；合成语音上的数字。turn-patience：保留 2.5（话中停顿相同，没有指令的局 18/360 对 22/180）。低开销配置（单元 0.1 秒）只对 S1 有利，在 S3 闭环三项里三组都变差，两个级联后端没有指令的局从 3–5/45 涨到 18–19/45，原因待确认，不能当默认。旧默认的话中停顿首跑 40/64 之后复测 62–64/64，原因待确认。机时：lab-gpu-a 本轮 3 小时 48 分钟（加 gpu-lab 45 分钟），已停机。

- 12-18 合并 eval1（Sonnet 接手完成，我用原始数据复算：S2 三组 131/270、192/270、134/270 与报告一致，配对看级联加 Qwen3.8 在 39 个任务上更好、9 个更差；合并时 session.py 与 compat 冲突，保留 compat 的 shield 版；453 项测试过）。第一份成绩单（同一套 90 个任务×3 遍，GPU 独占，版本 0bc110c）：任务完成：旧默认 Qwen3-Omni 49%，级联加 Qwen3.8(MTP) 71%，级联加 Omni 执行器 50%（所以收益来自执行模型，不是级联架构）；反应速度（默认配置）三组中位约 492-495 ms，被引擎 0.25 秒单元和执行器固定等待锁死；全双工行为 S3 没有一组达到 G1：改口接住三组都是 0/16（按设计说完 0.5 秒就动手），拖动 0/12（提示词没教），识别错词是级联最大损失（Qwen3-ASR 对合成语音整句准确率约 73%）；turn-patience 保留 2.5；低开销配置（单元 0.1 秒）S1 只对旧默认有利、S3 闭环变差（级联加 Qwen3.8 有 19/45 局没指令），原因待查。机时 lab-gpu-a 共约 4 小时 33 分，全部 TERMINATED。
- 下一批（Opus）：X1 执行器质量（S2 失败分析、教拖动、接收手策略，目标 S2 不低于 80%，GPU 用 lab-gpu-a）；X2 识别准确率（Qwen3-ASR 错词分析、真人语音、改进方案，GPU 用 lab-gpu-c 仅识别服务）；X3 低开销配置根因加改口和话轮设计（先不用 GPU，验证排 GPU 队）。子 agent 共用规则在 /home/user/workspace/agent-rules.md。

- 2026-12-18 14:1x UTC: merged x3 (468 tests pass). Finding: the engine lost the last ~70 ms of every unit's audio (29% of speech at 0.25 s units, 66% at 0.1 s units), which is why the low-overhead config got worse, and the default lost audio too. Fix: each unit takes all audio since the last one; command results wait up to 0.3 s for a frame captured after them. Optional `--correction-window` (cascade, default off): fake-model correction catch 16/16 (was 0/16). Not yet verified on GPU: S1/S3 command lists are in x3-lowoverhead.md section 5 and x3-correction.md section 6; queue on lab-gpu-a after X1 finishes.

- 2026-12-18 cycle: X1 (e156d1b, guide revisions from the dev subset) and X2 (8f64a14, ASR pre-roll option dropped, OCR screen-words kept) still running; lab-gpu-c and lab-gpu-a in use by them; nothing to merge.

- 2026-12-18: merged x2 (478 pass; test_media timing test flaky under load, passes alone 3/3). Findings: of the 73 percent sentence accuracy, most differences are harmless (number format, small words, case, a request split in two turns); only 12 to 13 percent change the meaning (sound-alikes, UI text, names). Keyword-all-correct 88.5 percent now, 93.0 percent [89, 95] with `--screen-words ocr` (OCR of the screen as ASR context plus replacing spans that sound like an on-screen label), no wrong replacement in 4,320 transcripts. No ASR model beats Qwen3-ASR-1.7B overall (Whisper turbo better on English, worse on Chinese). Pre-roll option dropped (no effect). Real-human read speech: WER 2.8 to 7.1 percent, so the synthetic voices are the harder case, but no conversational/noisy speech tested. Projected S2 for cascade+Qwen3.8: about 74 to 75 percent (estimate, not measured). End-to-end validation (x2-results.md section 6) queued for lab-gpu-a after X1. Shared venv needed pypinyin installed (now in dev extras).

- 2026-12-18 cycle: only X1 still running (92fa744, optional recall of the request in follow-up calls); lab-gpu-a in use by it, others TERMINATED; X2/X3 validation queued behind it.

- 2026-12-18 15:3x UTC: dispatched a1 (route A minimal: open full-duplex front + Qwen3.8 executor, gate on handover accuracy first, same-machine comparison with route B; lab-gpu-c, 6 h cap) and s3x (S3 items 3/4/5/6 to at least 40 samples each, root cause of interrupt failures, fix behind a flag; no GPU). X1 still on lab-gpu-a. eval2 (X1+X2+X3 combined, plus ablations) goes on lab-gpu-a after X1.

- 2026-12-18 15:4x UTC: dispatched osw (OSWorld-Verified turn-based baseline with Qwen3.8 via the official Qwen agent, about 50 tasks without accounts; lab-gpu-d for the model, one new CPU VM lab-cpu-a with nested virtualization in staging; OSWorld VMs may reach the internet; step 2, the duplex adapter, design only).

- 2026-12-18 16:0x UTC: owner asked for a red-blue team (a simulated user sharing the screen and talking to our agent) and said not to start from minimal versions. Dispatched four parallel agents on a shared contract (/home/user/workspace/redteam-design.md, outside the repo): rtcore (red-team engine: slow Gemini planner, fast frame-level trigger layer, takeover, bystander, dynamic grading, exploration and frozen-regression modes; new GPU VM lab-gpu-e for the blue side), rtvoice (voice bank with accents, disfluency, acoustic environments, open cloning TTS and ElevenLabs, validation against real accented speech; lab-gpu-f), rtworld (8+ realistic offline apps and 120+ tasks, suite world), rtjudge (soft-metric judge, failure clustering, reports, regression-set management). ElevenLabs key provided by owner (Creator plan, 300k chars/month, no overage allowed).

- 2026-12-18 15:54 UTC cycle: 8 agents running, none finished. x1 7 commits (latest: executor frame-size option), rtworld 2, rtjudge 1, others none yet. VMs: lab-gpu-a (X1), lab-gpu-c (A1), lab-gpu-d + lab-cpu-a (OSW) running; lab-gpu-e created by rtcore, now TERMINATED; lab-gpu-f TERMINATED. Red-blue record contract settled (blue_heard, command grade+reason, takeover start/end pair, goal_change reasons, run.json, case.json owned by rtcore).

- 2026-12-18: merged the rtvoice interface commit 45e0a56 (voices package: Style, VoiceBank, apply_acoustics with 5 profiles, Piper engine, 54 Piper voices of which 25 weighted 0 for non-commercial data licences; 18 tests pass, 1 skipped without piper-tts) so rtcore can build on it. Note from rtvoice: in the cafe and laptop_office profiles the automatic gain lifts pauses to -26 to -35 dBFS, above the cascade's 0.01 RMS speech threshold, so the blue side will hear 'speech' all the time there; that is realistic and is itself a finding to test.

- 2026-12-18: merged rtvoice b03ec46 (ElevenLabs engines elevenlabs-v3 and elevenlabs-flash, streaming, 36 voice entries: 18 library voices x 2 models incl. Indian, Chinese-, Japanese-, Korean-, Spanish-, German-accented English and standard, Beijing, light Sichuan, Taiwan and Singapore Mandarin; key read only from file, sent only in the header; per-VOICES_HOME ledger refuses requests beyond ELEVENLABS_CHAR_BUDGET, default 150000; 23 tests pass, 1 skipped). First-chunk latency, 1 sample each, local network: Flash 0.17-0.18 s, v3 0.41-0.49 s.

- 2026-12-18 16:2x UTC: merged s3x (497/498 pass; the one failure, test_cascade_e2e described-target, also fails intermittently on sd-server under load, 1 of 3 runs on each). S3 now has item 3 interrupt 40 cases (3 timings, 10 kinds x zh/en), item 4 40, item 6 56, item 5 56 (40 new distinct sentences, near and far); old cases kept and reported separately. Item 3 rule now counts only old-request commands that actually ran (old rule optional); re-judged eval1 with gpu-lab/s3x/scripts/rejudge3.py myself: old default 2/6 -> 5/6, cascade+Qwen3.8 5/6 (its one failure was the harness ending early, now fixed). Item 6 cascade+Qwen3.8 failures 9/15: 6 latency (1.1 s dialog closes 0.60 s after speech, click arrives 0.70-0.74 s; moving button missed by 6-10 px), 3 mishearing 'Undo that'. Item 5 failures (12/16 all groups) are all 'name + click the button' sentences. New cascade switches, default off: rejoin window, addressee judge (both needed together on fake models). X3 fix confirmed locally: digital silence holes in ASR audio 29 percent and 71 percent median before, 0 percent after. GPU command list in s3x.md section 7 (about 3 h).

- 2026-12-18 16:3x UTC: merged a1. Route A (open full-duplex front + Qwen3.8 executor) failed its gate and was stopped before building the back end: Realtime-Venus-Omni 9B handed over a correct task in 39/193 = 20 percent [15, 26] of offline cases (rerun with a 10 s wait 44/193 = 23 percent), threshold 70 percent; I re-summed the per-item counts from gpu-lab/a1 (S2 25/90, pause 3/64, correction 0/16, bystander 11/16, fast 0/5, interrupt 0/2). Main cause: the front says 'I'll click Checkout' or 'Done' without emitting the handoff tag (59 of 90 S2 requests); when it does hand over, median 4.4-5.1 s after speech. Prompt variants 0-17 percent, MiniCPM-o 4.5 21 percent. Decision: route A paused; reopen only with a front that passes the same gate tool (server/tools/route_a/gate.py, about 10 min for 193 cases) at >= 70 percent and <= 1 s median; candidates: a trained front (route C) or Sophon-Realtime v2. Items 6, 5, 2 continue on route B. lab-gpu-c used 44 min, TERMINATED.

- 2026-12-18 16:3x UTC: dispatched three more lanes: spd (end-to-end speed on the cascade: full latency breakdown, speculative executor start, earlier first line, prefix cache, image size, fast-model split for simple steps, motion prediction; each behind a switch and checked on S2 and the s3x suite before becoming default; lab-gpu-c, 10 h), c1 (route C stage 1: distil Qwen3.8 into a faster student by rejection-sampled closed-loop trajectories; S2 and s3x tasks strictly held out, training tasks from the world suite, generated variants and public GUI data; new lab-gpu-g, 20 h), net (public deployment of sd_server with HTTPS signalling, token auth, STUN/TURN, cross-internet measurement with netem loss and jitter, robustness fixes, one-command real-Mac re-verification flow without renting a Mac; up to two small CPU VMs lab-net-a/lab-net-b). Running now: x1, osw, rtcore, rtvoice, rtworld, rtjudge, spd, c1, net.

- 2026-12-18: owner approved one more InstaBox Mac lease (24 h minimum, about $12) for real-client re-verification over the public internet; delegated to net, to rent only after the public deployment and the one-command flow are ready, delete the lease right after.

- 2026-12-18 17:0x UTC: merged rtjudge (its 32 tests pass; full suite 494/497 with 3 test_media clock tests failing under load 58, 30/30 alone). Delivers: record checker, 21 failure kinds with one-line evidence and clustering, Gemini soft metrics (flash main, pro cross-check), Markdown + single-file HTML reports with an 8-lane timeline, regression ledger RT-0001..., SCOREBOARD section format only (no rows). Checked against eval1 converted to the record format (945 episodes, 0bc110c): cascade+Qwen3.8's 30 no-command episodes split automatically into 19 misheard and 11 heard-but-idle, matching the manual analysis; flash says success where the checker says failure in 26/550 = 5 percent [3, 7]. Gemini spend 16.39 USD of 40. Pending: freezing calls rtcore's redteam.modes.freeze (not yet wired), tactic-linked failure kinds only checked on samples.

- 2026-12-18 17:xx UTC: regression found by spd on lab-gpu-c (sd-server 9d7c8ff, cascade+Qwen3.8 MTP, S2 90 episodes): since the X3 merge each unit carries all audio since the last one, so unit lengths float 0.24-0.26 s while the draft gate needs >= 0.25 s of silence; drafting waits for a second silent unit in 59/90 (eval1 0/290) and speech-end to first command at the client rose to a median 911 ms (eval1 605). Same accumulation in gated_turn (old default), so it is presumed affected too. spd fixes it first as a standalone commit (silence counted in received samples, one implementation for both paths), validated on S2 latency and the mid-sentence pause item; rtcore told to hold the 500-episode run and case freezing until the fix lands; c1 told to compare only on the fixed commit.

- 2026-12-18 16:54 UTC cycle: 9 agents running, none finished since rtjudge. New commits: x1 8 (no change), osw 2, rtcore 13 (freeze_case shim reverted), rtvoice 4, rtworld 6 (calendar app), rtjudge 3 (calls redteam.modes.freeze), spd 4, net 5, c1 0 (lab-gpu-g not created yet). VMs running all owned: lab-gpu-f rtvoice, lab-gpu-c spd, lab-gpu-d + lab-cpu-a osw, lab-gpu-a x1, lab-gpu-e rtcore, lab-net-a/lab-net-b net. Waiting on spd's draft-gate fix.

- 2026-12-18: merged rtjudge's second round (050b118; judge tests 21 pass 1 skipped): reads rtcore's actual records (tactic ids and why, input.wav, extra events), freezes only through redteam.modes.freeze, red-team faults (brain_failed) and unfinished episodes kept out of blue's numbers, new kinds 'mis-correction' and 'unanswered question'. Plumbing checked on rtcore's fake30 round (fake blue, scripted brain; not a score): 29 records conform, 8 failures in 5 groups, 5 cases frozen with the real freeze. Open for rtcore: e0010 did not finish (note.txt missing in a temp dir); judge and checker disagree on 5/29 fake30 episodes. Gemini spend 17.66 USD of 40. rtjudge will produce the first real report once rtcore has a real-blue round.

- 2026-12-18: rtcore on rtjudge's two findings: e0010 was an engine defect (editor task working directory not created; fixed 2e1a914, crashed episodes now moved to run/crashed/, ids not reused); of the 5 judge-vs-checker disagreements on fake30, the checker was right in all 5: 4 dyn_slide (click registered, screen unchanged; rtcore now keeps the page's clicked list in app_state/final_state, 230849d) and 1 dialog_confirm where the judge mixed 'should have confirmed' into success. Sent rtjudge back to make the checker the sole source of success and keep confirmation strictly a soft metric. rtcore ran 59 real-blue episodes on 105dc0c before the draft-gate fix (marked pre-fix, not scored) and is idle on GPU until the fix lands.

- 2026-12-18 17:3x UTC: merged spd-silence 630ca55 (silence after speech measured on the engine's unit clock in one place, turn_policy.silence, used by both GatedTurnBackend and CascadeBackend; 51 affected tests pass). lab-gpu-c validation by spd (exclusive, cascade+Qwen3.8 MTP, S2 90 x1, 3 desktops, code 948da14): drafting at the first silent unit 93/93 (pre-fix 31/90, eval1 290/290); speech end to first command at the client median 708 / p90 985 ms (pre-fix 911 / 1204, eval1 605 / 829); S2 64/90 = 71 percent [61, 79] (eval1 B 71 percent); mid-sentence pause item 64/64. About 68 ms of the remaining gap to eval1 is X3's real cost (audio only counts once it has arrived; aiortc's jitter buffer holds about 3 packets). Old default path verified by unit tests only. Latency numbers measured on sd-server between the X3 merge and this commit are inflated and not to be used.

- 2026-12-18 17:4x UTC: x1 finished without reaching 80 percent: final config 57d019d S2 198/270 = 73 percent [68, 78] vs a same-stack baseline rerun 197/270 (27 better, 26 worse, p = 1.0); held-out 73/90 -> 68/90. I recounted the raw runs: final2 198, final 201, final960 192, baseline 197 of 270, so run-to-run spread is about 5 episodes. Category effects: drag 0 -> 11/12, wait-for-state 1 -> 6/6, banner 0 -> 2/6; keyboard tasks (editor, file manager) 31 -> 21/36, no-command episodes 28 -> 37. S1 mean 587 ms (misclicks 51 -> 7). Failure census of eval1's 78 B failures: ASR-related 26, drag 12, off-screen target 14, scroll 5, should-have-waited 5, banner 6, multi-line slips 7. Decision: x1's guide, settle wait, request recall and 960 px frame go in only as switches, default off; harness fix (keep s3x's implementation) and raw model text in the trace go in. Dispatched x1b (port onto sd-server first, then find why keyboard tasks regress, keep the gains, target 80 percent on held-out; new lab-gpu-b) and eval2 (second full scorecard on current sd-server: new baseline, each new switch alone, old default re-check, x1 guide group after x1b merges; lab-gpu-a, 12 h).

- 2026-12-18: c1 has lab-gpu-g (us-central1-b, SPOT) and its first commits (generated training pages and tasks: 13 product domains, 29 task families, zh/en, random layout/theme/size; leakage check rejecting sentences similar to S2/S3 or containing S2 entities, about 1 percent rejected; training voices exclude the two evaluation voices; raw-request collector; rejection-sampling dataset; scripted self-check 53/60, checker defects fixed). c1 found a harness defect: cascade.worker --workers N passes --display, which argparse prefix-matches to --display-base, so all workers land on display :90; no local experiment script used it (grep of gpu-lab); eval1 used closed_loop.run. eval2 fixes it first in a separate commit (allow_abbrev=False plus a test).

- 2026-12-18: rtcore started the formal 500-episode find run on lab-gpu-e (4 desktops; blue = cascade + Qwen3.8-27B-FP8 MTP + Qwen3-ASR-1.7B, eval1 group B config, code e45e5113235f including the silence fix 599b019, recorded in run.json; red brain gemini-3.8-flash; 18 percent of episodes use ElevenLabs Flash voices). About 3.5 episodes a minute, about 2.5 h. The 59 pre-fix episodes (blue 105dc0c) are kept in gpu-lab/rtcore/remote/res/prefix_105dc0c as reference only. New event voice_error added to the record contract.

- 2026-12-18: merged eval2's c0e2f0e (allow_abbrev=False on the forwarding parsers of cascade.worker and closed_loop.run; 3 tests pass, the new one fails without the fix). eval2 runs everything through closed_loop.run and the bench entry points on code c0e2f0e.

- 2026-12-18 17:25 UTC cycle: 10 agents running, none finished. Commits since sd-server: osw 2, rtcore 26 (formal 500-episode run on lab-gpu-e), rtvoice 4, rtworld 9 (timed reminder and undo tasks), rtjudge 1 (checker is the only source of success), spd 12, c1 3, net 15 (one media fix: a lost audio packet no longer drops the packet before it), x1b 0 and eval2 0 (just started). VMs all owned: lab-gpu-f rtvoice, lab-gpu-c spd, lab-gpu-d + lab-cpu-a osw, lab-gpu-a eval2, lab-gpu-e rtcore, lab-gpu-g c1 (SPOT), lab-net-a/lab-net-b net; lab-gpu-b for x1b not created yet.

- 2026-12-18: merged rtjudge round three (90defe5; judge tests 22 pass 1 skipped). Success comes only from the checker; the judge's 'was it done' only measures its own disagreement with the checker and lists those episodes for review; prompt v2 reads app state incl. clicked and keeps conduct (no confirmation, silence, tone) in soft metrics only; checker-undecided episodes (success null) kept out of scores. Judge-vs-checker disagreement, flash A: fake30 5/28 -> 3/28 (the 3 left predate clicked), eval1 53/945 = 6 percent -> 36/945 = 4 percent [3, 5]; samples 0/69. Remaining eval1 disagreements: search 8, mail reply 7, S3 interrupt-then-checkout 6. Rule for these: a checker changes only if it contradicts the literal request (a checker bug), never to match the judge's preference; rtjudge to list each with evidence. Gemini spend 27.86 USD of 40.

- 2026-12-18: merged x1b's port of x1 (23432ce, 3e5c991, 6782d1a): guide (--exec-guide, cascade 'guide'), settle, recall and exec image size are switches, default off; I checked that the default executor prompts are byte-identical to sd-server for 1 and 4 lines, described or not. Raw model text goes into each step's trace. s3x's episode-end fix kept; new desktop test covers x1's wait 3000 case. 73 cascade tests pass. x1b continues on lab-gpu-b (europe-west4-a, SPOT: on-demand GPU quota is 0 or out of stock in every region it tried).

- 2026-12-18: rtjudge listed the 21 remaining eval1 judge-checker disagreements (redteam-judge.md section 12): 5 checker defects, all s3_interrupt (the checker only reads checkedOut; old default checked out 4 times with a charger nobody asked for, cascade+Omni once with every item twice); 1 ambiguous (speaker added 0.48 s after 'stop', inside the 1 s grace); 15 judge errors (search 8: text never reached the box, typed and query empty; mail reply 7: the page has no send button, replying is the whole task). Decisions: fix the s3_interrupt checker (cart only holds items from the original request, at most one each; timing stays with the tactic rule), done by eval2 as a separate commit with both rules reported so eval1 stays comparable; ambiguous case left as is; judge prompt v3 adds 'a typing command succeeding does not mean the text is in the box, read typed/query', re-measured with flash A on eval1 only; mail task unchanged.

- 2026-12-18: first 100 episodes of rtcore's formal find run (blue e45e5113235f, cascade+Qwen3.8 with the silence fix; red gemini-3.8-flash) copied to gpu-lab/rtcore/remote/res/find500_first100; I recounted from grade.json: 98 decided, 50 succeeded = 51 percent [41, 61], en 24/48, zh 26/50, 2 undecided (stopped mid-way). rtcore's first look at failures: mishearing, questions left unanswered (the cascade rarely uses say), misclicks after being hurried. Not comparable with S2 (harder tasks, multi-task sessions, tactics, noisy voices). rtjudge asked for the first formal report; full 500 expected about 19:35 UTC.

- 2026-12-18: merged eval2's a783656 (S3 interrupt checker: checked out with only the first request's items, at most one each; 22 bench tests pass). eval2 queue on a783656: baseline, guide on (S2 x3 + S3 + S1), screen words, correction window, rejoin+addressee, low overhead, settle/recall/960 px (S2 x1 each, 960 also S1), baseline S2 4th pass for in-service drift. Old default group ran on c0e2f0e (no source difference for that path). Interrupt item reported under both rules; eval1's item re-judged under the new rule.

- 2026-12-18 17:54 UTC cycle: 10 agents running, none finished. net 19 commits (now on the InstaBox step: create needs an Idempotency-Key), rtcore 28 (find500 running on lab-gpu-e), rtworld 11 (checker tests for every app), rtjudge 2 (judge v3 re-measured; report on the first 100 pending), spd 12, c1 3, x1b 0 and eval2 0 beyond sd-server, osw 2 (quiet since 15:5x, still within its caps). VMs all owned: lab-gpu-f rtvoice, lab-gpu-c spd, lab-gpu-d + lab-cpu-a osw, lab-gpu-a eval2, lab-gpu-e rtcore, lab-gpu-g c1, lab-gpu-b x1b, lab-net-a/lab-net-b net.

- 2026-12-18 18:24 UTC cycle: 10 agents running, none finished. osw has no new commits since 15:5x but is active (labels and scripts written at 18:21-18:22, report draft uncommitted). spd 17 (speed.md first configuration results), net 21 (Mac rented, public.sh reruns), c1 4, rtcore 31, rtjudge 4. VMs all owned.

- 2026-12-18 18:3x UTC: merged rtjudge (6893bd7; judge tests 24 pass 1 skipped): judge v3 (eval1 disagreement 36/945 -> 24/945 = 3 percent [2, 4]); failure kinds tuned on real red-blue records (hearing judged on content words against what red actually said, tactics only blamed for the kinds they provoke, per-segment grouping, dropped duplicates not failures; groups 32 -> 20); first red-blue report docs/plan/redteam-report-1.md (find500 first 100, blue e45e5113235f): success 50/98 = 51 percent [41, 61], success with all tactics passed 40/98 = 41 percent. Main failures of 58: hearing 23 (40 percent; misheard 17, 11 of them Chinese, e.g. on-screen words 重置 -> 中之), starting too early 10 (17 percent; 5 under correction or split speech), unanswered questions 9 (16 percent; the question tactic passed 1/12), misclicks 9 (16 percent; volume slider drag at one point 3, back to top 2), other 7. No visible difference by language or by voice source (ElevenLabs 9/18, open 41/80). Approved judge v4 (every task in a multi-task episode) and raised rtjudge's Gemini cap from 40 to 55 USD (spent 32.94).

- 2026-12-18 18:4x UTC: dispatched three lanes from the first red-blue report: qa (blue answers user questions by voice without disturbing the running task; lab-gpu-h), turn2 (starting too early under corrections, split speech and pauses, without getting slower; lab-gpu-i), asr2 (keyword-accurate recognition under accents, fillers, noise, far field and code switching: red-blue test set, context biasing, front-end, newer models, fine-tuning on synthetic speech that excludes eval sentences and voices; lab-gpu-j). Each new behaviour behind a switch, default off.

- 2026-12-18: regression set workflow fixed: after find500 ends, rtjudge selects and numbers cases (RT-0001..., 1-5 per failure group by size, misheard split by missed word, no red faults or undecided episodes, aim >= 50) and freezes them locally through redteam.modes.freeze into gpu-lab/rtjudge/regression/cases/; rtcore copies them to lab-gpu-e and replays each 3 times on the same blue commit (mode=regress, case_id in card.json), reporting per-case reproducibility; rtjudge records results with judge --regression. Judge v4 committed (75892cf).

- 2026-12-18: merged rtvoice up to ff20075 (Kokoro, Qwen3-TTS, VoxCPM2 engines; 30 clone references, licences checked in refs/SOURCES.json: Common Voice 17 CC0, speechocean762 CC BY 4.0, Qwen3-TTS VoiceDesign outputs with no real speaker; voices.serve + VOICES_SERVER for GPU-only engines; ElevenLabs retries without double charging; default weights from the real-speech validation: per-language accent-group targets, 116 of 177 voices sampled, ElevenLabs and non-commercial Piper voices 0, voices much harder than real speech x0.3). Findings: clean synthesis is easier than real speech, laptop_office brings most accent groups close to real recordings; the same noise hurts real speech far more; heavy non-native English is too easy in every engine; ElevenLabs Flash misreads Chinese in 12-21 percent of sentences (v3 fine) -> rtcore told to stop Chinese Flash, rtjudge to flag Chinese+Flash 'misheard' failures as suspect and report scores with and without them.

- 2026-12-18: rtvoice done: merged its doc 1cc3061 (docs/plan/redteam-voices.md). lab-gpu-f TERMINATED (16:08-18:41 UTC, 2 h 33 min). ElevenLabs: rtvoice ledger 63,622 chars (cap 150k); account 73,931 / 300,000 used incl. rtcore. Pre-generated ElevenLabs v3 interjections for two voices (90 lines each) cached in gpu-lab/rtvoice/home/cache/elevenlabs-v3/ for rtcore.

- 2026-12-18: rtcore switched Chinese red speech from ElevenLabs Flash to v3 (bd4abd5), hot-patched into the running find500 for episodes started after 18:52 UTC (so this round mixes two red configs, recorded per episode in card.json voice_id). Chinese+Flash episodes up to #353: 40, of which 21 failed; their 'misheard' failures flagged as suspect, excluded from the regression set, scores reported with and without them. Freeze signature and case.json frozen from now on; rtcore will replay each frozen case 3 times on blue e45e5113235f.

- 2026-12-18 18:54 UTC cycle: 12 agents running (rtvoice done). Branch commits: rtcore 34 (acoustics start at laptop_office), rtworld 13, rtjudge 2 (regression picking), spd 24 (640 px for item 6), c1 6 (selection, curves), net 26 (lab-net-a stopping), x1b 1 (optional result_batch_wait), qa 32 (merged rtcore into its branch to drive red-blue runs; rtcore must merge before qa), osw 2, eval2/turn2/asr2 0. VMs: lab-gpu-f TERMINATED; running all owned (lab-gpu-c spd, lab-gpu-d+lab-cpu-a osw, lab-gpu-a eval2, lab-gpu-e rtcore, lab-gpu-g c1, lab-gpu-b x1b, lab-gpu-h qa, lab-gpu-j asr2, lab-net-b net); lab-gpu-i for turn2 not created yet.

- 2026-12-18: merged rtjudge 69d4bca (27 judge tests pass). Judge v4 (every task of a multi-task episode): first 100 disagreement 9/98 -> 3/98; eval1 24 -> 28 of 945 (both 3 percent [2, 4]). Chinese+Flash 'hearing' failures now go to the red team, scores with and without those episodes, excluded from freezing. voicecheck (gemini-3.5-transcribe on red's own audio, 74 lines, 0.03 USD): of the 11 Chinese mishearings in the first 100, 2 Flash ones confirmed as red mispronunciation; of 9 Piper ones, 4 were truly blue's, 5 failed on both recognizers (e.g. Piper reads 重置 with zhong instead of chong), so Piper Chinese also mispronounces polyphones. rtvoice resumed to add a pronunciation check to the voice package. Gemini spend about 38.2 of 55 USD.

- 2026-12-18: c1 interim (directional, shared GPU): teacher collection on lab-gpu-g, 16 desktops, about 2,500 episodes/h, teacher success about 60 percent on generated tasks, about 1,200 episodes by 18:55. Offline first-step agreement with the teacher (300 steps): untrained Qwen3.5-4B 56 percent [50, 62], untrained Qwen3.5-9B 82 percent [77, 86]; 4B after a 100-step LoRA on 800 teacher successes 55/55 on a seed-split dev set (untrained 35/55). Told c1 the seed-split dev set is near in-distribution: hold out whole task families, measure agreement on teacher steps from S2 (eval only), and run S2 closed loop as soon as a usable student exists. lab-gpu-g (SPOT) preempted twice, about 10 min lost, resumed.

- 2026-12-18 21:4x UTC: the main session restarted. 8 sub-agents (asr2, spd, rtjudge, x1b, turn2, rtvoice, qa, osw) had died around 19:0x with API 503 'no available accounts'; rtcore, rtworld, c1, eval2 stopped with the old session; net finished (real client over the public internet 12/12). gcloud credentials expired (reauthentication needed; not re-logging in by rule) and application-default credentials are unavailable, so VMs cannot be listed or stopped through gcloud. By SSH: lab-gpu-h, lab-gpu-b and lab-cpu-a were idle and shut down from inside; lab-gpu-a still runs eval2's queue on its own (kept); lab-gpu-c/lab-gpu-d/lab-gpu-e/lab-gpu-g/lab-gpu-i/lab-gpu-j unreachable at their last known IPs (probably stopped or preempted, unconfirmed). Loop cron re-created.

- 2026-12-18 22:0x UTC: merged x1b (result_batch_wait switch, x1b.md; 33 engine tests pass): dev set only, 180 each, lab-gpu-b exclusive: all switches off 120 = 67 percent, x1's setup 132 = 73 percent, x1's setup at 1280 px plus result_batch_wait 143 = 79 percent [73, 85] (31 better, 8 worse vs off, p < 0.001); causes found: 960 px misses the file manager's thin menu bar; follow-up calls looked at half-finished batches and answered none; the guide raises a first 'none' on a few clear requests (one sentence 0.07-0.34 -> 0.73-0.88 probability). Held-out not yet run, so 80 percent not claimed.
- merged net (public deployment: HTTPS with a Let's Encrypt IP certificate, token required off loopback, media on UDP 50000-50099, loss recovery and data-channel fixes, session limits; 85 touched tests pass). Real OpenDive client over the public internet passed 12/12 on an InstaBox Mac (Finder, TextEdit with Chinese, Calculator, takeover, voice, reconnect 2.8 s after a 41 s UDP block; command round trip median 114 ms, n=8). Client issue: multi-character computer.text reaches Calculator as its first character only. Mac ran under this morning's lease (billed to 12-19 09:51); month's macOS cost shown $4.07, extra charge 待确认. Firewall rules kept, tag opendive-net only; opendive-net-deny-internal-udp must be deleted before tagging a GPU VM.
- merged c1's pipeline (generator, leakage guard with family hold-out, collector, rejection sampling, training and eval scripts; 12 tests pass). Collected data and checkpoints are still on lab-gpu-g (unreachable); 1,841 teacher episodes, 949 successes by 18:58; untrained Qwen3.5-9B first-step agreement 82 percent; no S2 evaluation yet.
- osw finished: OSWorld-Verified with Qwen3.8 (thinking off, 50 steps), 35 of 50 results copied: 25/35 = 71 percent [55, 84] (os 7/10, chrome 6/10, vs_code 7/10, calc 5/5); 15 results (writer 10, calc 5) still on lab-cpu-a's disk. Per-step latency median 45.8 s with 8-11 envs on one GPU (prefix cache hit 4 percent). Branch conflicts with sd-server, merge pending. spd finished, branch conflicts, merge pending. gcloud re-login in progress with the owner.

- 2026-12-18 22:1x UTC: my mistake: the net merge conflicted (x1b's result_batch_wait vs net's stall_seconds and public-address options) and a following `commit -am` recorded the conflict markers in __main__.py and engine.py as merge commit 1916c08, which I pushed. Fixed forward in f071254 (both sides kept; 86 tests pass), then merged c1 (5c33a6e). Rule for myself: merge one branch per command, stop on a non-zero merge, grep for conflict markers before any commit.

- 2026-12-18: merged rtcore (red-team engine; 20 tests pass). find500 finished at 19:25 UTC, all 500 records in gpu-lab/rtcore/remote/res/find500. 105 episodes (21 percent) fell back to a scripted red brain (Gemini unreachable through the local relay at episode start) and are reported apart. Gemini-brain episodes: success 222/388 = 57 percent [52, 62] (en 58, zh 57; one task 69, two 48, three 40); scripted-brain 39/103 = 38 percent. Hardest tactics: question 6/77 = 8 percent, correction 10/40 = 25 percent, self-repair 14/40 = 35 percent; far-field 5/30 = 17 percent. Chinese+Flash episodes: 44 (listed in run.json phases). lab-gpu-e idled 19:25-21:48 (2 h 23 min) after the agents died, shut down from inside at 21:48. Next: rtjudge full report and freezing, then replay on lab-gpu-e once gcloud works.

- 2026-12-18: merged rtvoice 87e76f6 (36 voice tests pass). Cause of red mispronunciation: Piper huayan uses espeak-ng Mandarin rules with no polyphone disambiguation (front-end audit of 69 polyphones in 76 UI sentences: huayan wrong 19 = 28 percent [19, 39], Kokoro 16 = 23 percent, g2pW 6 = 9 percent); eval1's form_reset_zh '重置 heard as 终止' was red mispronouncing, not blue mishearing. Fix: 91 UI polyphone words respelled with single-reading homophones before synthesis (spoken text unchanged), enabled for 8 Chinese Piper/Kokoro voices. Self-check: local faster-whisper large-v3-turbo (not Qwen3-ASR) checks keywords by toneless pinyin; failing lines retried or dropped; failures treated as suspect until the false-alarm rate is measured on GPU.

- 2026-12-18 22:2x UTC: self-check after the owner's report: the machine overload 21:40-22:11 (5-min load 63-120, 1-min 161, memory 92 percent, disk waits) was caused by me resuming 12 sub-agents at once; each restarted heavy local work. The agent runtime restarted around 22:11 (host not rebooted, up 4 days); all sub-agents and the pending gcloud login flow died. Load now 0.4, nothing left running. Added a local-resource rule to agent-rules.md; future resumes at most 3 at a time.

- 2026-12-18 22:2x UTC: owner logged gcloud back in. VM check: only lab-gpu-a RUNNING (eval2's queue, at img960, then the 4th baseline S2 pass); every other opendive VM TERMINATED (lab-gpu-f,lab-gpu-c,lab-gpu-d,lab-gpu-e,lab-gpu-g,lab-gpu-b,lab-gpu-h,lab-gpu-i,lab-gpu-j, lab-cpu-a, lab-net-a, lab-net-b). Resumed batch 1 of at most 3: eval2 (finish queue, stop lab-gpu-a, write eval2.md), rtjudge (find500 full report + freeze), spd (merge sd-server, resolve conflicts). Waiting: rtworld, qa, turn2, asr2, rtvoice GPU measurements, x1b held-out run, c1 data on lab-gpu-g disk, osw 15 results on lab-cpu-a disk, rtcore regression replay on lab-gpu-e.

- 2026-12-18: merged spd (493dcc8; 100 key tests pass after its sd-server merge). All speed switches off by default. On lab-gpu-c exclusive, S2 90 x1: speech end to first command at the client median 704 ms baseline; speculative drafting at 0.1 s silence + trailing silence 451; + 1-packet jitter buffer, early click lines, motion tracking 387. Final combination without the jitter change vs baseline: 452 vs 704 ms, S2 68/90 vs 64/90, fast screen change 42/84 vs 33/84 (late-correct failures 22 -> 8), stop-when-done 58/60 vs 60/60, bystander 42/56 vs 43/56. Images below 1280 px hurt accuracy (640: 69 -> 61). Prefix cache 0 hits. Pending before changing defaults: rerun stop-when-done and bystander (about 15 GPU minutes); jitter-buffer cost under network jitter.

- 2026-12-18 22:4x UTC: merged rtjudge's find500 report (docs/plan/redteam-report-2.md). I recounted from grade.json by recorded brain: gemini 395 / scripted 105; Gemini episodes decided 388, success 222 = 57 percent [52, 62]; excluding Chinese+Flash 200/347 = 58 percent. Failures 241: hearing 77 (32 percent), unanswered questions 55 (23 percent; question tactic 6/77), misclicks 28 (12 percent), starting too early 27 (11 percent), missed corrections 11 (correction tactic 10/40). Far field 5/30. English Flash may also mispronounce (10 hearing failures missed by both recognizers; still counted as blue's until rtvoice checks). Regression set frozen: 116 cases RT-0001..RT-0116 (rtcore b8a15c0), handed to rtcore to replay 3 times each on blue e45e5113235f. Gemini spend 41.48 of 55 USD.

- 2026-12-18 22:47 UTC cycle: 3 agents running (eval2 on lab-gpu-a, x1b on lab-gpu-b, rtcore replaying 116 cases on lab-gpu-e); all other VMs TERMINATED. Local load 12.6 (under 16). Waiting to resume, max 3 at a time: rtworld, qa, turn2, asr2, rtvoice GPU measurements, c1 (data on lab-gpu-g), osw (15 results on lab-cpu-a). Branches osw, rtworld, qa, turn2 conflict with sd-server and need their owners to merge it first. Noted Skysurf (a 4B single-model full-duplex prototype shown in replays, not open source) as evidence for route C's single small model.

- 2026-12-18 22:5x UTC: owner decision: drop the pipeline route (recognise speech, judge whether the user has finished, executor writes commands) entirely, direction and route. Route B marked abandoned in sota-plan.md; route C (one open model, natively full-duplex: listens, watches and acts at once) becomes the main route. Stopped pipeline GPU work: eval2 stops lab-gpu-a and archives what ran; x1b stops lab-gpu-b and archives; rtcore validates the replay machinery on at least 10 cases and stops lab-gpu-e. Not resuming qa, turn2, asr2 (pipeline-specific). Kept as route-independent: S1/S2/S3 benches, OSWorld runner, red-blue engine, voices, world apps, judge, regression set, public deployment, client compat.

- 2026-12-18 23:0x UTC: owner: 'all in' on one model that listens, watches and acts together. Shared contract /home/user/workspace/native-design.md (0.2 s steps; per step audio + latest frame + command results in, one of <wait> / one command line / say out; integrated as engine backend `native`; training data format; labels only from the harness's scripted policy and rules, no closed models, no pipeline teacher; eval sets held out). Dispatched four lanes: native-arch (base model survey and measurement, prototype backend, training recipe; lab-gpu-c), native-data (large-scale time-aligned data from world apps, c1 generators, red-blue tactics and the voice bank; cloud CPU VMs + lab-gpu-f; GCS bucket in staging), native-train (training framework, multi-GPU SPOT after quota check, first training run), native-eval (one-command eval of the native backend on S1/S2/S3, the 116-case regression set, a fresh find round and OSWorld; lab-gpu-d).

- 2026-12-18: native-train quota check (read only): H100/H200/B200 0 everywhere; A100 40GB spot 16/region but A2 CPU quota 12 cores/region so only a2-highgpu-1g; A100 80GB 0; L4 8/region; RTX PRO 6000 spot 8/region, on-demand 0, G4 not counted against general CPU quota. Approved: spot g4-standard-384 (8 x RTX PRO 6000, PCIe, no NVLink) as lab-gpu-k, fall back to 4 cards; first training run capped at 80 card-hours; single-card bring-up first; no quota request.

- 2026-12-18 23:1x UTC: merged eval2 (pipeline final baseline archive; SCOREBOARD conflict resolved keeping both sides' rows) and x1b (archive). Owner asked what the pipeline route cost: at least about 36 GPU machine-hours today (single RTX PRO 6000; about 9 of them idle after agents died), about 60-65 USD at a third-party spot price (待确认), Gemini 8 USD for the red brain against the pipeline blue, about 20 sub-agents. Owner says he had forbidden this direction earlier; I found no such statement in this session's records or memory and told him so. Added an in-VM idle-shutdown watchdog rule to agent-rules.md (x1b found its watchdog never ran because pgrep -f matched itself).

- 2026-12-19 01:18 UTC：原生单模型四路因服务端 503 中断，已核对 10 台 GPU 机和 3 台 CPU 机全部 TERMINATED。恢复底座选型、数据录制、训练与推理共用输入编码三路的轻量工作，评测等接口就绪；去掉重复调度，不重启级联路线。

- 2026-12-19 01:18 UTC：上条的恢复是尝试，三路均在数秒内再次收到 HTTP 503（无可用账号），未恢复执行。未开机。下轮先用一路验证服务可用，再分批恢复。

- 2026-12-19 01:31 UTC：原生单模型四路已恢复。已合入首个候选 MiniCPM-o 4.5 的共享加载器、时序布局和音画编码（1206a2a、3cde85d、f820fea），主线定向测试 16 项通过。数据、推理、训练三路隔离组合（1df2779、1e80ea2、ad1ea4d）76 项通过；独立验证只改音频或截图会改变断点指纹，搬移目录不变。单卡推理已验证真实音画投影，训练反传与真实桌面采集待验证。

- 2026-12-19 01:39 UTC：采集与双语桌面任务库以清理后的快照合入（3b7bd04），训练工具及控制词元校验（5538d27）、固定步长原生后端（2e5a301）分别合入。主线定向测试 165 过，3 个桌面测试未运行；核对 148 种双语任务共 296 条，原 S2 仍为 90 条。按实机词表元数据配合分词替身，两条输入路径分别拒绝 106/106 个控制标记。140 个种子仅有 102 个文字规划候选，并非训练样本；真实桌面采集、反传、断点恢复和导出重载未验证。

- 2026-12-19 01:43 UTC：核对原生底座实验原始记录与全部八格定长计时。四条干净请求各换两种布局，整段输入原文提及目标 8/8，逐步两种历史均 0/8，三组均无合法操作。不能据此断定音频切片是唯一原因。无历史不换图等待中位 111 ms，非真实点击延迟。所有实验机器已确认停止。

- 2026-12-19 01:47 UTC：本轮开始时所有实验实例已关机。原生评测 181ca12 与 9ee619a 临时合并复测 181 项通过、3 个桌面用例未运行，116 例及 410 条录音摘要校验一致；分位数算法、回放末段和示例路径待修，暂不合入。继续做逐步输入对照诊断、评测修正与训练恢复验收自动化；真实采集仍待授权。

- 2026-12-19 01:50 UTC：原生评测以 32a4c93 的干净快照集成。合并快照定向 189 项通过、3 个桌面测试未跑；116 个冻结用例和 410 条录音摘要通过，S2 和 S3 闭环计划分别为 270 和 204 局。原生回放保留末段，模拟回报按采样边界交付，耗时分位数与底座报告一致。OSWorld 的 300 秒只限制发令。尚无训练后真实闭环成绩。

- 2026-12-19 01:52 UTC：合入原生训练自动验收工具，使用独立进程对照连续两步、暂停后续训及导出重载，默认不读整族留出集。临时合并快照 163 项原生定向测试通过，命令行帮助正常；仅验证验收逻辑，未用真实数据或权重运行单卡训练验收。

- 2026-12-19 01:57 UTC：原生模型离线诊断（3600214）复核 160 条原始对照，4 条录音各交换两种位置。固定独立 200 ms 音频投影，连续输入只提及正确目标 8/8、仅加音频分隔 7/8、插空助手轮 0/8。所有组都没有合法操作；目标词提及不等于点击成功。整前缀与增量首词相同 158/160。定向测试 168 项通过，实验显卡本轮 5 分 52 秒，已核实停机。

- 2026-12-19 02:17 UTC：合入逐步实时诊断 028947b；复算 4 条中英录音×两种布局，完整指令边界仅提及正确目标：原分轮 0/8、连续分段和拼接各 8/8。三种均无有效动作；连续两组各 118/118 步格式非法，耗时中位 790/857 ms，未达 200 ms 预算。177 项定向测试通过。显卡运行 13 分 51 秒，已核实关机。下一步验证共享的连续观察与临时决策布局，以及不生成长解释的原生动作读出。

- 2026-12-19 02:53 UTC：原生推理子任务因上游 HTTP 400 中断；保留解码对照工具 cc56182 与本机实验文件。已核实 10 台 GPU 实例全部停止，其余实验实例无运行中机器。分两路本地接续：核查解码实验记录；接入连续布局并复测训练、推理、评测接口。上次组合 98/99，未通过项是后端尚不接受 layout；未合入。

- 2026-12-19 03:03 UTC：复核中断前原生解码对照记录并合入离线工具与报告（f9830f2），184 项原生定向测试通过。4 条录音×两种位置，三组均无正确点击；非法首词拒绝 118/118 步未执行，受限解码生成的 88 条单击均未命中，4 局静音均生成操作。非闭环，不改部署和判分。

- 2026-12-19 03:10 UTC：持续分段训练、原生后端与评测参数已接通。组合定向 224 项通过，原失败的跨局回放另跑通过。训练使用 --layout segments，服务与评测使用 --native-layout segments；默认仍是 turns。等待参与训练，不进入后续可见历史。真实训练与连续布局实卡验收未跑。

- 2026-12-19 03:17 UTC：本轮开始时全部 10 台显卡机已关机，无其他运行中实验实例；基于 1eb8901 派出两路：限时单卡实机采集验证、采集与线上命令回报一致性检查。实录通过复核前不作为正式训练数据。

- 2026-12-19 03:25 UTC：原生录制、审计与在线推理共用命令回报格式。独立复核两段合成轨迹 42 步，及时回报由 4 处差异降至 0，延后一拍仍保留实际时序差异，旧数据审计拒收。227 项定向测试通过，不代表实际桌面采集或训练。

- 2026-12-19 07:47 UTC：03:26 实机采集因 us-west1-b 的 L4 资源不足未能开机，未消耗机时。现在重试，备用既有 lab-gpu-g，两台不同时开。另派时间结构化动作读出实验（借鉴 Thinking Machines 每 200 ms 交错的微回合）：比较文本命令、紧凑动作词元、动作头三种读出的每步成本，以及每步向用户流提交 1 个动作词元是否保留理解；用既有 lab-gpu-c，上限 60 分钟。全部实验机开始前均为关机状态。

- 2026-12-19 07:52 UTC：上次两项任务在准备阶段按要求暂停，未开机。现按要求恢复每半小时检查，并在原工作区重新派发桌面采集和 200 毫秒交错动作实验。恢复前确认 13 台机器均已停止。尚无新样本或实验结论。

- 2026-12-19 08:06 UTC：首批 Chromium 试录通过主线审计：训练 4 局 151 步、开发 3 局 91 步，共 222 步等待、19 步命令、1 步回答。核对 66 个文件、逐步音频与帧、20 条模拟回报和 17 个点击落点；抽查中文日历改口后点开目标事件。讲话期间没有操作标签，不能证明能边听边动。已安排分批扩量和单卡验收准备，未在这批实录上训练。

- 2026-12-19 08:13 UTC：已核实动作实验机停止，合入离线动作读出与语段重叠检查。换图强制点击写完中位（含排队）文本 267、紧凑词元 102、并行头 71 毫秒；仅用合成样例拟合的两个头各 8 局都在前导静音时误判，独立点击各 0/16。原生定向 244 项、重叠专项 8 项通过；分支默认套件 941 过、2 旧级联失败、1 跳过、27 未选，不能称全过。试录满足工程验收数据条件，固定开发抽样全等待可获 50/54，但无真实模型验收结果。

- 2026-12-19 08:17 UTC：原半小时调度正常，无重复任务。开始时 13 台实验机均停止。首批录制的 39 个训练文件和 27 个开发文件指纹与审计清单一致。已安排单卡两步工程验收、固定时序误点对照和主讲话语内动作标签核验；尚无实卡训练结论，正式扩量未执行。

- 2026-12-19 08:24 UTC：首次单卡实录验收在环境准备阶段停止。复核 decord 0.6.0 Linux 发行包内 top_level.txt 实际 7 字节、RECORD 登记 17 字节。未进入模型投影或训练，0 批次，无验收结果；机器实开约 81 秒，已确认停机。保留原验收条件，先离线核查安装来源。

- 2026-12-19 08:27 UTC：合入训练集专用主讲附加语、确认和打断等对照，以及固定与变时序动作头对照工具。真实排除清单下 220 个种子得到 165 个文字候选，覆盖中英文各 11 类，未实录。原生定向 262 项通过，原七局审计仍通过。动作时序与读出定向 30 项通过，未实测变时序训练的误点率。

- 2026-12-19 08:46 UTC：原半小时调度仍在，开始时全部 13 台实验机已停。独立复核新环境 89 个依赖、23,708 个安装文件与交接包，已派出干净环境单卡验收，以及首批实录向紧凑词元和并行动作头的样本映射检查。未重复发起采集扩量，尚无新增训练结论。

- 2026-12-19 08:58 UTC：合入紧凑动作样本映射与覆盖审计。复跑 285 项定向测试，训练 4 局 151 步可用，开发 2 局 54 步可用；含滚动的 37 步整局被排除，保留原始数据。另一次单卡验收已核实停机，环境和快照核验后在处理器预检遇到 AttributeError，训练仍为 0 批次。

- 2026-12-19 09:16 UTC：原半小时调度有效，轮次开始时 13 台实例均停止。新离线缓存通过两种处理器加载与五项错误拒收复核，未加载权重。已派出实录单卡重验、200 毫秒动作头实录训练与回放入口、扩量前分区核查；正式扩量尚未执行。

- 2026-12-19 09:27 UTC：单卡复验 cd07ec7，独占 RTX PRO 6000，已确认停机。固定权重、离线处理器、实录音画投影及训练前开发评测通过；给定正确历史的两局整行 0/54（等待 0/50、命令 0/4），词元 81/240，损失 7.1248。训练首批媒体嵌入原地写入触发 PyTorch 叶张量异常，实际更新 0/2，未反传或导出；本地复现与修复中。

- 2026-12-19 09:27 UTC：合入只读采集分区检查。67 项定向测试通过；复核新候选 725 个，其中主讲对照 459、常规训练 243、开发 23，尚未录制。试录 train/dev 共用 1 个音色，不作为未见音色泛化证据；当前新开发方案无中文，不能作双语评测。

- 2026-12-19 09:29 UTC：合入实录动作头拟合与开环配对入口。原生定向 298 项过、1 项因缺 PyTorch 跳过，换用已核验的 PyTorch 2.8.0 环境单独补跑通过（小型 CPU 张量，不是底座训练）。两种读出共同可用训练 151 步、开发 54 步；全等待对照首动作 0/2，开发集无文本目标。

- 2026-12-19 09:34 UTC：合入媒体嵌入梯度修复（a6a66d6、b8e89e2）。独立复现旧版本 3 项叶张量原地写入错误；修复快照原生定向 298 项过、4 项缺依赖，换用锁定依赖在 CPU 复跑 4 项均过。分支全套 986 过、1 跳过、27 未选，另有媒体诊断帧率 1 项首次失败、单独重跑过。微型随机模型可反传，不代表完整底座已完成更新。

- 2026-12-19 09:48 UTC：原半小时调度正常。50e34b7 首次在独占 RTX PRO 6000 上完成两步实录 LoRA 更新，连续与恢复曲线相同。两局开发集（正确历史）损失 7.1248 → 2.7600，词元 81/240 → 122/240，整行仍 0/54。正式验收未过：逐步参考与合并前向有 6/240 个最高分词元不同，旧等待 232 处与未来媒体 8 处同形扰动差异均为零，恢复后导出重载未执行。已安排离线排查，另复核双语采集分区及 200 毫秒读出实验入口。

- 2026-12-19 09:54 UTC：合入显式的训练专用试录音色复用选项，默认仍严格排除。复测 69 项通过。按固定范围重算：原严格方案开发候选英文 23、中文 0；可选方案开发英文 22、中文 42，两组训练候选 686 和 368。仅规划，旧录制与文本仍排除；开发未覆盖打断、改口、旁人等，不能作为完整双语全双工评测。

- 2026-12-19 10:03 UTC：合入分段前向诊断。64 项离线测试通过；独立复跑随机小模型合成对照，54 步 240 个目标的记录逐字节一致，3 处首选变化均有一侧并列，最大分数差 0.00390625，不能解释实卡最大差 23。另据实录阶段已回传的开环记录，两种动作头训练点击各 11/11，开发各 0/4；变时序实测尚在运行。

- 2026-12-19 10:16 UTC：半小时调度未重复创建。检查时仅变时序动作实验机运行，仍有日志回传。派出两路本地工作：核验同一底座的视觉空间读出是否可行、准备只读加载第 2 步断点的逐层对照。未新增云实例或启动正式采集。

- 2026-12-19 10:22 UTC：复核 50e34b7 实录动作头与合成时序实验并合入报告。合成 8 组各 504 步，含排队与写回均未超过 200 ms。二选一前导四步时，变时序使两头提示后漏点各从 24/24 降到 0/24，未见位置仍无命中；单圆变时序仍各有 12/12 静音误点。非闭环，实验机已确认停机。

- 2026-12-19 10:36 UTC：合入[视觉空间读出实验](native-spatial.md)，独立复跑 55 项测试通过，CPU 随机小模型四组各 84 局。方图、横图、竖图的图块映射通过；每个有提示分组自主首动作严格命中均为 0/8。前导 3、4 步时空间头各格候选坐标命中 4/8，静音后仍为 4/8，同图异声双命中 0/4，固定选色即可解释。已纠正原坐标分类旧位前导 4 步的候选命中为 1/8。另复跑断点诊断合成测试，20 项异常拒收，追踪文件逐字节一致；真实权重的逐层偏差仍待核实。

- 2026-12-19 10:46 UTC：独占 RTX PRO 6000 只读复核 50e34b7 第 2 步断点（cf1a37b 追踪工具）。两局 54 步、240 个监督位置，原失败文件逐字节一致；合并与逐步参考首选不同 6/240，词元命中分别 122 和 121，最大分数差 23、最大逐词损失差 0.89614。全部位置在第一个解码层输出已不同，54 步的保留前缀在注意力之前的值投影均有差异。输入、逻辑位置、旋转编码、可见范围检查及同形重复和隔离对照未见差异。分别重排、缩短序列、切换因果掩码表示时首选变化 3、6、5 处，不可相加。不能只归因于注意力，也未证明唯一根因。未重训，正式一致性验收仍失败，实验机运行 278.202 秒后已确认停机。

- 2026-12-19 10:48 UTC：原半小时调度有效。并行推进同图异声的空间读出、独立双语开发场景、首层算子归因和正式采集分批清单与审计。本轮仅离线准备，未新增实录，试录仍为 7 局 242 步。

- 2026-12-19 10:53 UTC：合入同图异声配对训练与可复算的计时回放入口，49 项定向复测通过。原 28 局为 12 对不同提示音与 4 局静音，逐对核实仅提示当步的音频和点击标签不同；分开比较全等待历史与写回训练点击的历史。仅做机制对照，尚无实卡配对效果。已并行准备自然语言桌面闭环，用应用最终状态衡量成功。

- 2026-12-19 10:55 UTC：合入独立双语全双工开发脚本，87 项复测通过。重算原三个分区候选数不变。新增开发窗口可规划 863 英、1912 中；从种子重算完整角色互换四局组仅英 6、中 31。覆盖同词不同说话人、同问题不同首帧、改口与接管等。仅为文字规划和模拟验证，实录后须重算完整组，暂无新增模型成绩。

- 2026-12-19 10:57 UTC：合入独立首层投影与注意力诊断工具，单线程 CPU 随机模型 8 项复测通过，旧追踪输出保持一致。未变更实际模型、训练和验收路径；未上卡，不据此判定实卡根因。此项独立于桌面闭环与采集推进。

- 2026-12-19 11:18 UTC：合入[研发北极星](PRINCIPLES.md)。每 15 分钟审查方向，不把复盘周期当成实验期限。先比较基模在陌生桌面任务上的能力上限，再看语音、交错和时限下的变化。优先自然语音闭环与训练数据，保留能区分失败原因的探索和负结果。

- 2026-12-19 11:29 UTC：复核[基模选型资料](../research/open-desktop-bases.md)的固定版本、模型元数据和论文对照条件。首轮将通用视觉、桌面专项和原生音画分开比较，另用相同底座系列对照；外部任务成绩、许可声明和静态接口证据不代表本项目实测。另在原实现复现 9 项中断与会话隔离失败，正常对照通过，实际客户端执行未测，修复中。

- 2026-12-19 11:32 UTC：服务启动入口只保留显式本地原生模型和无动作协议联调，不再默认回放点击打字或选择级联；新部署模板默认仅测协议，已有环境须显式配置。本地 100 项定向测试通过（不含尚未合入的中断与会话隔离回归）；训练批次 9 项离线测试通过，未训练。原生闭环六局在主机预检时因禁止非特权用户命名空间而中止，未执行桌面、未加载模型，不计分。测试机运行 80.771 秒，已确认停机。

- 2026-12-19 11:38 UTC：合入中断撤销、会话独占及独立回归。协商时登记名额，旧线程收完才释放；中断后阻塞的旧动作不得再发送，旧回报不取消新动作。原实现 10 项新增测试 9 败 1 过，修复后联合定向 128 项全过，含两种布局中断后不残留未发送按键。仅服务端内存与线程测试，不证明真实客户端按键行为或自然语音停手能力。

- 2026-12-19 11:46 UTC：按研发北极星复盘，优先区分基模理解、定位、原生听觉与实时输入损失。合入独立开发任务及三组适配入口：12 个完整任务和 6 个单步任务，全文字、整段语音与持续交错分开测。联合替身测试 189 项过，18 条指令与排除索引、7 局试录的初检通过。未测真实权重，不能排出名次。已有机器的隔离桌面条件尚未核实，专用评测音色待确认；静态诊断不能替代闭环。

- 2026-12-19 11:47 UTC：常规服务端测试初跑 1068 过、1 失败、20 跳过、27 未选。旧定位测试的假模型在收到成功回报后再次要求点击，不是同一命令重发；相邻用例也可能在回报已到后继续等待下一轮而超时。只修正测试桩及两项的观察时机，保留严格断言。最终版本该文件 4 项独立复测均过，未重复跑全套。

- 2026-12-19 11:54 UTC：复核[历史底座实验](../research/explore-d-bases.md)的原始首点与控件框。按 Qwen3-Omni、Gemma 4 12B、MiniCPM-o 4.5 顺序，桌面图命中 58/60、38/60、2/60，ScreenSpot-v2 命中 87/96、68/96、8/96；同题但前两者整段语音、后者按秒输入，采样也不同，不是同条件智能排名。将 Qwen3-Omni 纳入直接音画候选，不恢复旧话轮控制。另独立核对 14 张 OSWorld-G 公开截图与无真值评分工具。同图三局试录对照已安排，尚无本轮模型成绩。

- 2026-12-19 12:00 UTC：独占 RTX PRO 6000 上运行冻结 MiniCPM-o 4.5（适配器 5a68c32），3 局试录同屏首决策。完整文字为 1 次拒答、2 次不合格式，完整合成语音为 2 次拒答、1 次不合格式，两侧均无合规动作，6 次均正常结束。已核对输入和模板摘要，未保存完整答复，不能追溯具体格式错误，更不能归因于听觉或定位。未执行动作，非闭环；实验机运行 267.466 秒，已确认停机。另复查历史 Gemma 4 12B 中文 36 局（4 句合成语音）：首点全部落姓名框，末次点击全部落右侧蓝钮，不能区分颜色、方位与主操作偏好。后续固定画面换指令及交换按钮位置，不能把末点改算成功。

- 2026-12-19 12:06 UTC：合入 Qwen3-Omni 原生整句音画对照。核实固定快照五份配置与索引、模板、特殊词元及 15 个分片的参数键归属；四组入口 221 项离线替身测试通过。未实测新加载路径的权重、速度和任务能力，未恢复旧话轮裁判。

- 2026-12-19 12:09 UTC：复盘确认单点定位不能代表多步决策。独立复核 17 张原图、20 次请求（14 个公开定位题和 3 对试录文字与合成语音）及独立的 192 条双语文字反例，重跑结果与两份离线自检记录一致。推进同题实卡比较，并核查试录中根据实际操作后画面调整下一步的可测范围；本轮尚无新增模型成绩。

- 2026-12-19 16:24 UTC：Qwen3-Omni 与 Gemma 4 12B 的真实离线处理器分别通过同批 17 条文字和 3 条合成语音的输入核验；已核对原始波形长度和各自的图像、语音特征，未做权重推理。试录开发 3 局的 8 个后续决策波形摘要均与各自首步一致，开关前后两图仅 1090 个像素变化。实卡和闭环仍缺隔离证据，本轮另有控制面认证阻塞，未开机。转向核查已有动作序列的副作用、跨步纠错及训练标签时机偏差，不把协议测试当能力成绩。

- 2026-12-19 16:27 UTC：逐步回看 7 局示范，只在收到回报的下一拍预测非等待，训练 12 次预测中 8 次时机正确、4 次多发，开发 8 次预测中 5 次时机正确、3 次多发；首发全部漏，后续非等待时机全中（含一次说话），每局结束都多发一次。与模拟回报和脚本冷却的固定节奏一致。这是给定示范历史的负对照，没预测动作内容，也不能断言模型已学到该规则。已安排同回报下继续、等待与收手对照。

- 2026-12-19 16:33 UTC：合入[历史动作序列审计](../research/command-sequence-audit.md)。独立复核 576 条记录与原表 64 格。同一英文三步题、两种提示各 8 次：Qwen3-Omni 与 Gemma 4 E4B 的完整命令均为 8/8，Gemma 4 12B 虽有正确前三条但每次追加填邮箱与提交等未要求的指令，完整命令均为 0/8。静态图上一次生成，不能证明实际执行、跨步纠错或全双工能力。

- 2026-12-19 16:37 UTC：合入[多步任务恢复审计](../research/multistep-recovery-audit.md)。两批历史回合式 Qwen3-Omni 各 100 局，原终态成功 55、49，成功且没有完成后已执行判错动作记录的为 41、31。首次达成前判错后终态成功为 0/33、0/35，其中首错为文本动作不符合当时要求的有 27、29 局。不是同条件原生评测，不能由此断言没有纠错能力或没有副作用。

- 2026-12-19 16:40 UTC：本轮未开机，控制面认证和执行隔离仍阻塞实测。围绕实际控件是否点中、任务完成是否收手，推进既有实卡落点复核、同回报不同决策训练对照、跨步结果归因和微型训练损失实验；不以局部离线结果替代真实任务成绩。

- 2026-12-19 16:52 UTC：合入首次达成、后续操作、终态丢失、显式结束及错误修复证据统计，不改原判分。233 项对照测试通过。另以两批历史 100 局日志核验，达成后已执行判错各 15、20 局，终态成功且未见该记录各 41、31 局；因缺实际决策帧关联，各 100 局实时恢复能力均为未知。另复核 50e34b7 两局开发录制：两头分别 7 次、4 次合法点击均未落入任何当拍已登记控件，整行与同拍控件判定均为 0/4，非闭环。

- 2026-12-19 16:53 UTC：合入可选的训练回报对照，110 项离线复测通过。真实排除清单下 1400 个种子有 787 个文字候选（英 460、中 327），七类齐全的组英 10、中 11。仅看回报下一拍的规则在旧两步替身后续命中 8/8，新 21 局替身后续为 6/12，非实录成绩。独立复算另一个微型随机模型的 3 种种子、两种训练损失各 36 局：重加权首动作词元后，后续仍各 0/16，非法输出从各 0/648 增至 4、4、17/648，不改训练默认值。

- 2026-12-19 16:56 UTC：按研发原则复盘：整句能力并不能证明持续交错时能保留同样信息，且当前单步动作集不覆盖键盘输入。安排 Qwen3-Omni 与 Gemma 4 12B 基于同一三段合成录音作因果分段实验，另核对历史文字动作错误的可判范围。认证及隔离仍阻塞，未开机。

- 2026-12-19 17:07 UTC：复核历史文字首错，按旧规则内容合格却当时不接受输入的分别为 24/27、28/29，均在第一次点击之前，不能断言当时焦点或听错原因。另独立复跑同一三段合成波形的 CPU 处理器实验。Qwen3-Omni 逐拍追加 38 次均改变旧末帧，微型随机塔还显示旧输出受新块影响；Gemma 4 12B 在 640 点帧边界可保留已收齐波形，非整帧需暂存样本，不能直接拼各包。只验证输入与结构，不代表真实模型交互或速度。

- 2026-12-19 17:10 UTC：据交错输入和文字时机实验，安排两种原生音画底座按同一逐步观察接口验证连续决策，同时分开制作输入框焦点训练和评测对照。仅本地离线，未运行大模型；控制面认证与隔离仍待解决。

- 2026-12-19 17:31 UTC：合入[输入焦点与收手诊断](../../server/tools/ceiling/focus_probe.md)，新增 35 项测试，独立复跑基模对照 268 项通过。80 局内存表单中，始终输入正确文字却忽略焦点和已有内容的脚本仅 16 局成功，另有 32 局没写入、16 局写错栏、16 局重复追加。这是确定性负对照，不是模型成绩。仅在进程内操作，不修改普通适配器不接受 `type` 的约束或正式判分。

- 2026-12-19 17:35 UTC：合入独立的[输入框训练对照](native-data.md)，按同一句请求构造七种可见状态，包括展开后栏位对调、已填好不再写。109 项定向复测通过。按冻结清单和 7 局试录重建全部分区，原五个窗口的候选数不变；新窗口 70 个种子保留两个完整英文组，共 14 个文字候选、2 条去重语音请求。中文没有剩余合规音色，不借用开发音色。未实录，未训练。

- 2026-12-19 17:39 UTC：合入 [Qwen3-Omni 逐拍决策参照](../../server/tools/ceiling/qwen_omni_prefix.md)。独立复现并验证修复最终解码时中断仍提交点击的问题，61 项定向测试通过。用修订版 `bb2cebc`、真实处理器和随机小声学塔在 CPU 重跑同三条合成波形，两组各 41 拍，除耗时外逐拍记录与原实验一致。每拍换图而非只给首图时，末拍声学位置合计由 102 增至 118，776 个可比声谱帧中 181 个变化。按事件分段能保护已提交的声音，但并非无损。未加载预训练权重，不是闭环或实时成绩。

- 2026-12-19 17:40 UTC：合入 [Gemma 4 Unified 逐拍决策参照](../../server/tools/ceiling/gemma_prefix.md)。独立复现并复验：先到的单个采样点不再移到后到回报之后，结束后不再发令，最终解码时打断不提交。联合基模对照与相关数据测试 430 项通过，普通环境跳过的 6 项另在锁定处理器和两层随机模型上全部通过。无事件时分包与整段的最终表示一致，跨画面、回报或动作时原位封存不足一帧的尾音并记录补零。不接产品、不操作真实桌面，尚无新权重对照成绩。

- 2026-12-19 17:46 UTC：按[研发原则](PRINCIPLES.md)复核主动询问的训练缺口。7 局试录共 242 步，仅一次 `say`，之后没有用户答复；常规训练 368 个文字候选中 22 个 `question` 是用户提问、模型回答，持续讲话训练 686 个候选中 63 个 `listen_confirm` 是用户要求等待确认。这两种都不是模型发现歧义后先问再做。安排同一请求下唯一目标直接做、同名先问、听到不同回答或叫停后分流的训练对照，并复核旧实验未输出 `wait` 时到底提议了什么。未新增实录或训练。

- 2026-12-19 17:50 UTC：独立复核 [AgentNet 固定版本](https://huggingface.co/datasets/xlangai/AgentNet/tree/d76ee50a63fad81cfdbe576416757d7c2091ed50) 的 4 条 Ubuntu 人工操作演示（GIMP 与 LibreOffice Impress 各 2 条，56 张原图）。48 个非首步、非终止决策里，32 处屏幕主体明显变化，其中 22 处下一操作的点击或拖动起点附近也变化、动作未完全重复且来源未标错或冗余。只有 11 处当前及全部历史均为普通左击，其余 3 处要求拖动、8 处历史超出公共协议；不删除历史凑数。仅用于新旧画面配对诊断，公开训练演示不代表未见任务，演示落点不是控件框，来源终止标记不代表独立验收。原始资料只留仓外。另复算现有整句对照可用的独立中文合成音色为零；[候选声源](https://huggingface.co/csukuangfj/icefall-tts-aishell3-vits-low-2024-04-06/tree/57345c004e13ed640e408c4c29ab56187b18f065)的说话人映射尚未证实，不凭表格顺序指定身份。

- 2026-12-19 17:58 UTC：独立复验上述 11 对 AgentNet 画面，固定原指令和此前左击历史，只把当前画面换成上一步操作前的画面。缩放至 1280×720 后主体和演示点附近的变化仍保留。忽略屏幕、重复上一点击的规则在 9 对中比固定中心更接近演示点，距离中位数分别为 192.65、560.30 像素；两种规则在每一对上换图前后的距离差都为零。不能凭单张图的距离推断利用了画面，也没有控件命中或真实任务结果。

- 2026-12-19 17:58 UTC：核对三局开发试录的原始麦克风、像素、回报和动作历史，两个逐拍参照按同一观察顺序核验了 91 拍中的 81 拍，80 拍有示范替身回答。8 个推进动作可表示 6 个；第 0 局 5.4 秒键入超出合同，当拍仅核验输入，后 10 拍不再喂入。此处 Gemma 和 Qwen 扣除生成预留后还分别剩 370 和 25727 个位置。24 个分段前缀中，Qwen 声谱相对连续编码全有变化，7 个声学位置数也不同。先独立实验受限键入，再看上下文；同拍内排序是模板约定，回报时间为模拟时间，未测预训练权重。

- 2026-12-19 17:59 UTC：合入[未完句回答复核](../research/unfinished-action-audit.md)，独立重算 456 条旧 Qwen3-Omni 回答。只说“请输入”的中英文与四种提示组合均提议输入未给的示例姓名；要求画面没有的灰色 Help 时，7 条指向灰色 Cancel、1 条只计时。上滚、下滚的两种语言及前缀、成句均只给向下的正值。静态画面、独立合成片段、同题重复，未执行操作。明确首步可先做，不等于可以补猜缺失值；复测应同时检查反向要求和目标不存在的情形。

- 2026-12-19 18:14 UTC：合入[主动询问训练对照](native-data.md)。首版 50 个应打开结局里固定选四月就能猜对 40 个，且讲话重叠统计拒绝新场景。改为每组 11 局、月份双向配对，补齐询问与焦点训练的重叠审计。独立复测 160 项通过，旧六个窗口逐字段不变；新窗口有 6 组英文文字候选，中文无剩余合规音色。用标记波形和模拟界面重放全部 66 局，四月、十月各开 24 次，24 对落点均不同，12 次旁人代答、6 次叫停均未打开。六组没有成对互换主讲和旁人的身份，不能证明模型学会辨人。未实录、未训练；模拟 `say` 不会真正发声或显示。

- 2026-12-19 18:15 UTC：合入[可选开发语音条件](../../server/tools/ceiling/README.md)，只接受固定版本 CustomVoice 的 Serena 和 Aiden，另报结果，不改变默认入口、训练或正式评测。二者有朗读质检记录，未在已查电脑任务索引中发现使用。独立复核了身份、发布权重与配置摘要及 8 种预留冲突，84 项定向测试通过。工具只能验证记录和波形一致性，仍需外层来源及发音审核。尚未生成这 18 题的语音。

- 2026-12-19 18:16 UTC：合入仅离线逐拍研究可显式选择的[短文本输入对照](../../server/tools/ceiling/gemma_prefix.md#三局开发录制的覆盖范围)。独立复核三局试录：只增该动作时，Qwen3-Omni 可重放 91/91 拍，Gemma 默认 4096 可重放 81/91 拍；第 0 局 5.6 秒收到键入回报和第 4 张图，需 4877 个输入位置加 32 个生成预留，超出 813 个位置。仅将实验上下文改成 8192 即可重放全部 91 拍，两个 Gemma 条件共有的 82 份处理器张量摘要一致。这是研究设置的限制，不是权重上限。真实处理器、示范替身，不是模型会键入或已完成任务的证据。原 18 题指纹和默认协议未变。三路联合定向测试 552 项通过，跳过的 6 项另在锁定 Gemma 环境全部通过。

- 2026-12-19 18:20 UTC：从历史原答和矩形独立复算 Qwen3.8-27B-FP8 与 Qwen3-Omni 直接定位。同一批 ScreenSpot-v2 英文 96 题（按原文件名 95 张图），双方都中 84，仅前者中 4，仅后者中 3，均未中 5。两边都给点击坐标时各独中 3 题，净差 1 题来自 Omni 给了输入命令。共同未中都在目标框短边不超过 32 像素的 41 题中，其中 4 个图标、1 处文字。渲染页 80 题仅 29 张图，四格依次为 77、2、1、0。历史同卡分时、文字加截图，不是语音；服务模板、量化及单像素扰动等条件不同，不能据此决定多步基模取舍。另查独立多步演示的供给与缺时钟时可用的监督，不混入已封存的开发演示。

- 2026-12-19 18:29 UTC：只用 4 局训练试录复算无时钟反例。151 步中 139 次等待、11 次点击、1 次 `say`。拿掉声音、时钟、回报及等待历史，仅保留当前 RGB 和先前决策画面、动作，会得到 20 种状态，11 种兼有等待和行动标签；10/11 次点击遇到同状态也标过等待。另一个独立问题是 `read_steps()` 只给新图，先过滤等待再恢复屏幕会丢掉 10/11 次点击的当前画面。7 次后续点击全来自两局改口，未证明删去意图后仍能唯一决定落点。外部无时钟演示不直接混入原生时机训练。

- 2026-12-19 18:36 UTC：合入[无时钟演示的使用边界](native-data.md#只有动作前画面和示范动作能教什么)。独立复核两局改口：此前 2 次、3 次点击分别同时符合两种要求，随后目标分叉，示范点只符合新要求。另复跑 66 局模拟澄清训练；即使已知要点击并保留最初请求和提问，去掉用户回答后，24 个提问后点击至少错 12 个；保留截至当时的各段标记波形，未发现点击冲突。不使用缺失关键意图的演示直接监督动作参数。

- 2026-12-19 18:37 UTC：复核[保留视觉主干引入听觉](../research/open-desktop-bases.md)的候选。Qwen3.8-27B 与 DuplexJev-27B 的 851 个语言键对应，但分片不同，不能据此判断权重相同。按固定版本编码和两帧合并规则，两段各一秒分别编码需 14 个位置，连续两秒只需 13 个；不能把独立编码后直接追加当成连续听觉的等价实现。仅静态核对，不是迁移或推理实测。

- 2026-12-19 18:41 UTC：Qwen3.8-27B、Qwen3.6-27B 和 UI-Mate-27B 用固定版本真实处理器在 CPU 核查 AgentNet 的 4 条轨迹。独立复核 11 对新旧图和 4 个起手共 26 份输入，统一协议下三方的请求、动作历史、提示、词元、掩码和像素张量逐题一致；11 对换图只改变像素张量。腾讯单调用格式的 26 份另测输入各多 95 个词元，单列不混报。三者保留在同题权重对照中，本轮未运行权重。

- 2026-12-19 18:41 UTC：外部训练供给只核查元数据，跳过上述 4 条开发演示并排除对应应用族。4996 条 Ubuntu 元数据中，对 VS Code 和 VLC 按离线任务描述、受限词汇与重叠检查得到 7 条和 3 条候选。复核了公开材料读取回执和本地隔离索引；标注的 128 步不是可用动作数。逐步动作与画面、用户意图和时钟未核验，训练准入为 0 条。

- 2026-12-19 19:04 UTC：上述外部候选停在索引核验。公开根目录未列出逐任务位置表或独立脱敏动作清单，合并元数据没有字节偏移。无法保证只读取候选动作，未取外部训练轨迹或媒体。

- 2026-12-19 19:04 UTC：在 `a460dae` 独立重放 30 个受控时序，用真实引擎和会话账本、虚拟时钟、标记波形、替身解码和内存通道。下一拍虽已采样，旧点击仍可在模型读到新波形前发出；没有发送名额时，下一拍选择等待也不撤销已排队的点击。明确取消能拦截未发动作，但若后端已提交候选，它仍可能留在模型历史，不能当作已发送或已执行。未操作真实设备，未测口头喊停。

- 2026-12-19 19:04 UTC：从 MiniCPM-o 4.5 独占实卡的持续分段计时复算：8 局 118 步没有合法输出，110 个有后继包的步骤全在下一包后返回。若沿用记录中的服务时间、保留各包观察成本、只在分组末尾读出，且每次更新都零代价取消并从头重算，200、400 毫秒两个假设节奏下分别有 0/110、0/50 个窗口能在下一次更新前读出。不是新实卡测速。接着验证同一模型保留未提交计算、插入新观察和显式改撤未发提案，不把每次波形变化当作取消。

- 2026-12-19 19:15 UTC：原 118 步仅有整段计时，不能据此指定安全的插入粒度。保持原计算总耗时，假设每 4 个词元可插入新观察、暂停和恢复免费，按每局开头 5 包构造两种段内耗时分布：在一秒窗口内返回第一份计算且及时准备其余观察的局数分别为 8/8 和 0/8。是不可辨识反例，不是实测恢复速度。

- 2026-12-19 19:15 UTC：独立重放 39 对仅内存时序。单策略替身显式保留、替换、撤销或暂存未发草稿，草稿与已发历史分离；没有使用真实模型或设备。仍有反例：确认期间再次到来的观察可能赶不上发送。另把名额释放从调整容量改为对已收到的占位命令回报 `skipped/stale_context`，原实现和原型均可在读到这条回报前发出后续点击。原型只考虑了声音与画面；继续验证加入真实回报的统一观察边界，不据此改变产品。

- 2026-12-19 19:21 UTC：独立复跑 Gemma 4 官方两层随机微型主干，固定 4 个普通词元表示未提交的计算，序列共 164 个位置。后续图像、原始波形及暂态各自可影响读出；增量缓存和同掩码重算的首词分数最大绝对差约 2.09e-7。只在读出时屏蔽暂态，先前读过它的媒体仍会保留影响；从干净前缀重放新媒体，撤销后与从未插入暂态的对照最大差约 8.94e-8。合成输入、无预训练权重、未跨滑窗，不是语义或速度成绩。另一次性采时工具 5 项替身测试通过，未实卡计时。

- 2026-12-19 19:21 UTC：复跑 25 组、每组三种实现共 75 条内存时序。原型把通过会话核验的回报也列入须读边界，重现的第一条回报已先读再决定是否发送；若复核期间又到第二条回报和新音画，仍能先发旧点击再读到它们。固定一次复核范围不保证发送瞬间最新；继续区分有限的命令回报与可能持续到达的音画。仅检验机制，产品未变。

- 2026-12-19 19:32 UTC：独立复跑 Gemma 两层随机模型，两张完整合成图各 1100 个有效图块，序列 2232 个位置，跨过 1024 滑窗。使用完整已到达模态类型与真实键偏移时，增量续算及回退干净历史后重放与各自完整重算的注意力可见边逐行一致；只给新增模态类型会少 604450 条同图可见边。默认未保留过去状态的滑窗缓存不能事后裁回已滑出的键。非预训练权重，未测交互速度。

- 2026-12-19 19:32 UTC：对种子 3、4 的已录训练分叉，只在完整意图后的单个决策点对照原请求和改口。原麦克风、图像、历史操作及回报可复核；若移除改口，脚本首击两局都应提前 1.8 秒。固定原动作历史不等于去掉改口后原时序仍成立。两对分支的末 1 秒声音分别完全相同，末 2 秒仅看能量就能分辨是否改口，不证明听懂了内容。这组干预只作诊断，不入训练。

- 2026-12-19 19:38 UTC：修复固定采样先把已核验回报移到快照、再因断流或明确中断丢弃快照而丢失回报的问题。现在引擎持有回报直到后端 `add_text` 接受，快照只冻结回报边界。按原顺序交付，不把后来回报提前，也不重放随旧快照丢弃的同文自由文本或恢复旧动作。72 项定向测试通过；另用 40 个确定性随机时序共 12000 个事件核对 2421 批回报，均按预期只交付一次。仅限同一引擎内的交付，不等于模型已理解、设备已执行或跨重连持久化。

- 2026-12-19 19:38 UTC：合入独立会话回归。未修复版本 6 项有 3 项失败：断流、采样后明确中断、连续两次中断；正常、折叠等对照 3 项通过。修复后 6 项均通过，与引擎及原生后端联合复测共 78 项通过。没有更改客户端权限或口头喊停的识别机制。

- 2026-12-19 19:40 UTC：合入 [Gemma 交错增量研究内核](../../server/tools/ceiling/gemma_interleave.md)，不改产品或现有实验默认值。普通环境 73 项通过；另在锁定 CPU 环境复跑跳过的 8 项均通过，合并版本源码摘要一致。两层随机模型、两张完整合成图跨窗，增量继续与撤销后重放各自对比全量重算，两层可见边差异均为零，隐藏表示最大差分别为 2.38e-6、1.34e-6。只允许取走仍有效的候选一次，不代表已发或已执行。未验证预训练权重、真实模板下语义延续及持续到包时的进展。

- 2026-12-19 19:48 UTC：复核 `584e6e4` 连续到包反例。用随机主干推进暂态，强制提供合法最终行。每次在读出前登记新波形，8 次均能取走候选；改成在终止检查后至返回前、或返回至取走之间登记，分别 0/8，且两组暂态都在推进。正文缩为一个词元仍可在取走前过期。是受控事件次序，不是实际发生率。只保存计算进度不能保证有动作交付。

- 2026-12-19 19:48 UTC：主线和仓外原型各重放 18 种内存时序，核验、后端接收、策略替身实际读入三份回报记录逐项相同。16 条回报逐一释放名额的对照中，主线发出后续点击时尚未读入任何回报；仓外原型读完 16 条才发。修复回报丢失不等于已改变产品的发送时机；持续音画期间仍需验证交付与取消。

- 2026-12-19 19:59 UTC：复核 `1520f9a3` 的固定换图点击，每种表示 30 次。并行分类的读出中位约 0.35 毫秒，但截止至可提议为 50.71–54.05 毫秒，历史写完为 68.77–73.94 毫秒。指定了答案，不代表模型点对或动作已送达。只允许最终读出期间的音画稍后再处理，增加的机会恰好都伴有未读输入；不据此放宽过期或显式取消规则。

- 2026-12-19 19:59 UTC：独立穷举现有两个焦点组和六个澄清组的 189 种非空组合；按物理音色分开并保留最初 8 个质检候选，剩 21 种。若预先保证旧训练批次任意入选都不占用各一组焦点与澄清音色，至少要排除 339 个旧文字候选，且没有同时平衡正常焦点位置和月份排列的组合。另有一对训练与开发表单目标值相同，实际键入冲突待核。固定规划的反例，不是实录损失。旧计划未改，先检验扩展训练窗口和联合预留。

- 2026-12-19 20:18 UTC：在 `982e1df` 复跑 7 组 Gemma 真实处理器对照，不推进临时计算。加上同一提示、仅写标记为已发的动作并合并相邻文字后，5 组增量输入与逐拍参照一致，两层随机模型的注意力可见边逐行一致，隐藏表示最大差 5.73e-6 以内。带回报时，官方模板修剪空白、逐拍参照和分段编码分别为 2419、2420、2421 个位置；已取出未发送时，逐拍参照已保留动作。以后按实际发送核对历史，官方模板和自定义交错条件分列。官方模板在新用户音画前先结束模型回合，不能据此宣称能在未完成的计算中插入观察。未测模型能力。

- 2026-12-19 20:18 UTC：按 `8b6826f` 与 `982e1df` 分别复算原 1118 项计划。普通生成页有 24 项含输入目标，其中 23 项在内存重放得到 40 条键入命令，另 1 项接管路径未证实。原空表单正常完成时有 1 对训练、开发首字段会键入相同内容，话术检查不拦，加入命令后跨根检查才拦。预填或追加不一定发完整值。保持开发不动，将可证的输入冲突前移到采集前检查，实际命令仍须录后复核。

- 2026-12-19 20:18 UTC：按 `584e6e4` 复核扩窗 880 个焦点组和 15000 个澄清组，分区及首批质检音色排除后可选 30 和 72 组。五个可用物理音色中分一个给焦点、两个给澄清，30 种分配有 6 种兼顾焦点上下对调、相同语速下主讲与旁人换位和月份上下对调。保留全部早期候选则无可用音色。按既有实现，最省的平衡方案也与 369 个早期训练候选争用音色，另有 1 项键入冲突；若按帮助文字禁止反馈训练复用试录音色，中文反馈无候选。只扩大窗口不能解决，原计划不动，按实际采录目标核查预留后的覆盖。没有新增录制。

- 2026-12-19 20:30 UTC：合入[合成前必填文本检查](native-data.md#合成前检查必填文本)，开发固定，只列冲突的训练项。复验初版发现重复模式键可覆盖冲突、专用组预留词未计入；修订后两项均拦截。9 组定向测试 176 项通过。原 1118 项计划只报训练第 227 项，开发第 130 项不动；686 个专用提示和 180 个普通训练候选不推断键入，仍需实录后复核。未修改原计划或自动删除候选。

- 2026-12-19 20:30 UTC：按原顺序试算预留三音色后的 804 个训练、64 个普通开发候选，保留首批 8 项质检门槛。只在内存假设每个接受局 40 步，原调度即使达到训练 10000 步、开发 520 步且 52 个分类齐全，也可在 14 次选择性拒录后缺失中文同组的继续与改口、继续与接管。另一个 9 次拒录的反例中，两种配对各有 2、4 对，但三者共同组仍为零。采后要按同一语种和组核对三种分支，不能只看总量。没有把反馈、焦点、澄清、独立双工开发拿来凑步数，未运行真实采集。

- 2026-12-19 20:32 UTC：历史 Qwen3-Omni 在英文 ScreenSpot-v2 的语音和文字首点均为 87/96。按目标和框逐题复核：都中 84、仅语音 3、仅文字 3、都不中 6。95 个归档图名中只有一张有两个互斥目标，两路都只命中其中同一个；提示、判分和采样设置不同，不能据此说语音无损。已核对 18 题上限实验的 6 对完整任务：每对初始页面规格相同、所需提交状态互斥，但都有可共享的操作目标。实测须核实初始像素并按最终结果配对，不以首步相同判错。

- 2026-12-19 20:32 UTC：基模试验次序不按公开均分改动。同一 Qwen3.8-27B 的 OSWorld-Verified 数字，[官方卡](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md#L192-L219)为 84.3，[GUI-JEV 表 1](https://arxiv.org/html/2611.35786v2#S6.T1)为 60.11，配置未核齐。UI-Mate [独立示例](https://github.com/Tencent/UI-Mate/blob/1cb9e1e44ce856e23b593992b02efbd489943fcb/agents/ui_mate_agent.py#L165-L206)与[评测默认配置](https://github.com/Tencent/UI-Mate/blob/1cb9e1e44ce856e23b593992b02efbd489943fcb/osworker_bench/configs/osworker_benchmark/ui_mate.yaml#L35-L52)连同首图的上限分别为 5、6 张。统一条件仍只给当前截图和已执行历史，不混入多图设置。

- 2026-12-19 20:32 UTC：在 `302fa9d` 用真实 Gemma 处理器、两层随机模型和合成音画复跑 5 拍 25 个监督词元，逐词预测的可见范围一致。单独改变尚未到达的音画或回报，早拍损失与三个参数子集的梯度不变。错误地用后来的 639 个采样点填满首拍尾帧时，词元数和掩码不变，首词分数最大差却达 3.24e-5。下一步按实际到达的波形构造逐拍监督。未更新真实模型，未改变原训练验收。

- 2026-12-19 20:32 UTC：`302fa9d` 下原生服务两种历史布局共 12 项内存通道回归：2 个正常发送对照通过，10 个反例失败。明确中断或名额已满时，下一次模型输入仍出现通道未收到的点击、键入或结束命令。定位到后端在解析和实际发送前已写入候选；修复进行中。这不是用户口头叫停测试。

- 2026-12-19 20:36 UTC：合入[表单焦点实验](../../server/tools/ceiling/focus_probe.md)的独立入口。80 局中 64 局需要写入；之前即使给出正确键入行，普通整句语法也会拒绝。现在 Qwen3.8、Qwen3.6、UI-Mate 统一格式、Gemma、Qwen3-Omni 和 MiniCPM 可在生成前显式选择表单提示、允许的动作及历史。主会话复测 410 项普通对照、14 项锁定环境的随机小模型回归，均通过。另对 1550 组原语法返回值及 3100 次表单解析进行边界核对，未见偏差。仅内存表单和替身，未执行真实键鼠，未测权重的输入或失焦恢复能力。

- 2026-12-19 20:40 UTC：复核 `8abfde7` 的三份英语合成语音定位归档。用原生成器在本地重绘 9 个桌面得到 8 种 RGB，抽出的 60 题目标框全部与归档一致；没有原输入像素和波形的逐字节证明。按旧解析器只计首行普通左击，去掉一次同图同请求重复后，Qwen3-Omni、Gemma 4 12B、MiniCPM-o 4.5 分别命中 57、36、2 个，共 59 个不同组合。按每张图固定一个点最多命中 8 个；按每条请求固定一个点最多命中 55 个。4 条同请求跨布局换位，两图都中分别为 4、1、0 条。只有一个两请求均换位、四个目标框互斥的完整交叉组，不能外推。历史共享显卡、输入方式不同，未改原首击计分，非真实应用多步或全双工成绩。

- 2026-12-19 21:00 UTC：合入 [Gemma 逐拍训练入口](../../server/tools/native_train/README.md#gemma-4-unified-逐拍监督独立研究不参与上述验收)。两局自造录制驱动同一随机小模型的一次更新，按监督词元总数归一，选定的语言、音频和视觉参数均有更新，冻结参数未变；后局含不支持的 `say` 时整批不更新。127 项普通测试通过。合并树首次隔离启动的目录断言指向旧目录，校正后同进程 19 项中 1 项因内存不足失败；保持原限额，训练、逐拍参照、交错缓存分进程串行重跑，5、6、8 项均通过。不是预训练权重或正式训练验收。

- 2026-12-19 21:00 UTC：按完整文字与截图优先比较基模。既有命令行只读检查核实固定 18 题与 7 局试录隔离；未运行模型。另在待审原生命令修复中复现一个评测回归：模拟 OSWorld 已收到点击，但下一拍模型没有该点击历史，回报也缺动作说明。正式内存会话的定向回归通过不能覆盖该调用方，修订后再验。

- 2026-12-19 21:04 UTC：复核旧 OSWorld-Verified 的 Qwen3.8-27B-FP8 文字和截图实验，固定 50 题在本地有 25 个满分、9 个零分、1 个错误无分；另缺 Writer 10、Calc 5 的结束记录。旧报告的 25/35 不能当完整五应用成绩。50 轮限制的是模型调用，21 局出现过单次返回多动作，6 局实际非控制动作超过 50 个，其中 4 局满分。旧实现可保留多张截图，报告还记有经终端操作的情形。新对照分列模型调用和键鼠动作，不能和仅给当前画面、每次只允许一条操作的条件混算。

- 2026-12-19 21:06 UTC：按同一清单及 OSWorld 固定版本的公开规格独立复算 9 类互斥分组、18 项依赖计数。按初始化和文件判分依赖，优先核验 Writer 和 VS Code 设置各 1 项，另有 16 项办公任务需核查云文件参照和评分后处理，其余 32 项不在此候选范围。仅按元数据筛选，未读历史答卷选题；不代表任务离线可用、权限合格或六个模型已有同条件实测。

- 2026-12-19 21:07 UTC：原生服务按通道实际写出确认动作。未发候选不进下一次模型观察，名额不足时不阻塞音画、不自动补发，已发不必等执行回报。修订 OSWorld 语音变体：以实际写入通讯管道为提交点，等待回报期间不积压候选。用两种布局和内存读写重放上次反例，下一拍均能看到已发点击且回报带原动作说明。258 项定向测试通过，包含尚独立存放的 12 项会话回归；没有运行真实 OSWorld、实卡或口头叫停测试。

- 2026-12-19 21:09 UTC：核对截图版 [Freefall](https://github.com/walidboulanouar/freefall/tree/67d375713405aab12cea4bc5eadab121d822af71) 的命令行参数与固定源文件。Python `run --text` 可指定本地视觉模型，但要读取实际显示器，不接任意截图文件；该版 Linux 无头客户端拒绝直接驱动，后台只支持辅助功能控件，模拟帧不会随动作更新。`bench live` 是 macOS 测试应用的固定语音任务，不能当六个基模的纯截图多步比较。参数静态验证覆盖 19 个反例；另复核三端判定的 7 个内存用例。未安装或运行 Freefall。主实验沿用当前截图、完整文字、已执行动作历史和独立终态检查；不把工具退出码当成功。

- 2026-12-19 21:10 UTC：合入独立的原生会话黑盒回归。原 10 项失败与 2 个正常对照在修复后全部通过。最终合并树的普通联合测试遇到进程内存上限，保持限额分进程重跑，会话与训练 226 项、表单与逐拍 51 项均过；锁定环境另跑 19 项训练和推理用例均过。只验证替身、合成录制和内存通道，不是实卡或客户端验收。

- 2026-12-19 21:20 UTC：合入[文字与截图的同题比较](../../server/tools/ceiling/README.md#同一张图换目标两边都能做对吗)。12 个完整任务、6 个单步任务分列，另核 6 对同屏互斥目标，模型调用与执行动作分别计数。初版会把两边同样残留的上局状态当作干净起点；修订后独立从页面规格复原 18 个初态，均通过，6 类污染起点均被拒绝。单侧像素变化不再计同屏，仍在全量分母。合并树 152 项定向测试通过，仅用自造批次，未运行真实模型。

- 2026-12-19 21:20 UTC：独立复算旧文字 OSWorld 实验的 25 条满分历史，去掉等待和结束标记后，只按动作类型判断，点击与滚动能完整表达 1 条，点击与键入能表达 2 条。若再允许单键和组合键并兼有点击、滚动和输入，类型相容上限为 14 条，保持原轮次且每轮至多一条则为 7 条。未核对具体键值或文字，也不据此放开权限。这不是任务成功率的上限，原路线并非唯一路线。另在语音变体用内存环境复现控制器未给执行证据时也报成功，修订中。

- 2026-12-19 21:22 UTC：修正 OSWorld 语音变体无条件把 `step` 正常返回当成单条操作成功的问题。核对固定版环境，控制器的逐条执行结果未被转交。现只给同一模型已发历史和实际收到的新画面，逐条执行状态留空；不再编造成功或失败，原环境任务评分不变。独立复测 133 项通过，另用两种布局、两种控制器返回和画面变与不变的 8 组内存实验，核对动作只记一次，未经核验的状态和命令编号不进模型。未执行真实桌面操作。

- 2026-12-19 21:27 UTC：在 `43e92dd` 独立复核原 4 局训练试录的真实 Gemma 处理器输入，逐拍合同与 `94eb90c` 相同。每图预算 1120、回答预留 32 时，4096 可完整容纳 1 局 41 拍，8192 可容纳 2 局 81 拍；仅因长度被挡的第三局共 7 张新图，完整重放峰值为 8340 个输入位置，含预留需 8372。另一局在第 17 拍的 `say` 被合同拒绝，当拍只需 3647 个位置；扩窗不能解决。未跳过该动作继续喂回报，未加载预训练权重或训练。先验证显式简短问答与图像预算对实际画面变化的影响。

- 2026-12-19 21:37 UTC：合入六个候选的[完整文字与当前截图单动作诊断](../../server/tools/ceiling/screen_actions.md)，增加双击、右击、移动、有限文字、导航键与编辑快捷键。返回提议而非执行指令，不接入桌面、原 18 题或产品。367 项定向测试通过，独立复核 348 个可表达输入及 150 个拒绝输入。旧桌面历史只保留动作类型的汇总，不假定具体参数一定可表达。测试云授权已恢复，控制面核实全部实验机均已关机；实际模型与桌面仍需满足隔离要求。
